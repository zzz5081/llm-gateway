# routers/rag.py
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session
from sqlalchemy import text

from db import get_db, Documents, Chunks,ApiCall       # ← 你 db.py 里定义的类名
from deps import get_current_user
from ratelimit import allow
from rag.schemas import DocumentIn, DocumentOut, DocumentItem,AskIn,AskOut
from rag.splitter import split_text
from rag.retriever import retrieve
from rag.generator import generate_answer
import logging

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/v1", tags=["rag"])


@router.post("/rag/documents", response_model=DocumentOut, status_code=201)
def upload_document(body: DocumentIn,
                    current_user = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    # ① 限流 → 429
    # ② body.content.strip() 为空 → 400
    # ③ chunks = split_text(body.content)
    # ④ 写 documents（flush 拿 id）+ 写 chunks（enumerate）
    # ⑤ return {"doc_id": ..., "chunks": len(chunks)}
    if not body.content.strip():
        raise HTTPException(400,"内容为空，请重新输入")
    ok,used = allow(current_user.id,scope="upload")
    if not ok:
        raise HTTPException(429,f"已使用{used}，请稍后再尝试")
    doc = Documents(user_id = current_user.id,title = body.title,content = body.content)
    chunks = split_text(body.content)
    db.add(doc)
    db.flush()
    for i,t in enumerate(chunks):
        db.add(Chunks(doc_id=doc.id,idx=i,text = t))
    db.commit()
    return {"doc_id": doc.id,"chunks": len(chunks)}

@router.get("/rag/documents", response_model=list[DocumentItem])
def list_documents(current_user = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    # 一条 LEFT JOIN + GROUP BY 的 SQL，返回 list[dict]
        rows = db.execute(text("""
                SELECT d.id, d.title,COUNT(c.id) AS chunk_count, d.created_at
                FROM documents d
                LEFT JOIN chunks c ON c.doc_id = d.id
                WHERE d.user_id = :uid
                GROUP BY d.id, d.title, d.created_at 
                ORDER BY d.id DESC
            """),
            {"uid": current_user.id}).mappings().all()
        return [dict(r) for r in rows]

@router.post("/rag/ask", response_model=AskOut)
def ask(body: AskIn,
        current_user = Depends(get_current_user),
        db: Session = Depends(get_db)):
    # ① 限流 → 429（和 upload 同一套：10 次 / 60 秒）
    # ② body.question.strip() 为空 → 400
    # ③ hits = retrieve(db, current_user.id, body.question, body.top_k)
    # ④ 没有命中 → answer 明确说明 + sources 空列表
    # ⑤ 有命中 → answer 用降级文案 + sources
    ok,used = allow(current_user.id,limit=5,window=60,scope="ask")
    if not ok:
         raise HTTPException(429,f"你已使用{used},请稍后再尝试")
    if not body.question.strip():
         raise HTTPException(400,"输入为空")
    hits = retrieve(db,current_user.id,body.question,body.top_k)
    if not hits:
         return {"answer": "没有在你的文档里找到相关内容。可能的原因：文档还没上传，或者问题里的关键词在文档中没出现过。"
                ,"sources": []}
    try:
         result = generate_answer(body.question, hits)
    except Exception:
         logger.exception("RAG 生成失败 user_id=%s", current_user.id)
         return {"answer": "(生成服务暂时不可用，以下是检索到的相关片段)","sources": hits}
    # 记账
    u = ApiCall(user_id = current_user.id,
                model = result["model"],
                prompt_tokens = result["prompt_tokens"],
                completion_tokens = result["completion_tokens"],
                cost = result["cost"])
    db.add(u)
    db.commit()
    return {"answer": result["reply"], "sources": hits}