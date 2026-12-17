from sqlalchemy import text
from sqlalchemy.orm import Session

from rag.bm25 import BM25
from rag.tokenizer import tokenize

def retrieve(db: Session, user_id: int, question: str, top_k: int = 3) -> list[dict]:
    """返回 [{"doc_title", "chunk_idx", "score", "text_snippet"}, ...]

    ★ 只返回分数 > 0 的（BM25 的 search 已经帮你过滤了）
    ★ 返回的列表长度 <= top_k

    ★★ 这是【唯一的检索入口】：routers/rag.py 只调这个函数，它不知道 BM25 的存在。
        换打分算法（BM25 -> 别的词面算法）只改这一个函数，路由不用动。
        ⚠️ 但换【向量检索】不只是换打分 —— 它要在上传时预算 embedding 并落库
           （动 routers/rag.py 的上传分支 + 加表/向量库）。
           二期还要处理：现在每次 ask 都重建索引，实测 1000 块 ≈ 0.33s（线性增长）。
    """
    # ① 从 DB 取该用户的所有块（要 JOIN documents 拿标题）
    #    ⚠️ WHERE d.user_id = :uid  —— 这一条是权限，不是优化
    # ② 每块 tokenize，建 BM25
    # ③ terms = tokenize(question)
    # ④ hits = bm25.search(terms, top_k)
    # ⑤ 组装成 list[dict] 返回
    rows = db.execute(text("""
            SELECT d.title AS doc_title,
                   c.idx AS chunk_idx,
                   c.text AS chunk_text
            FROM chunks c
            JOIN documents d ON d.id = c.doc_id
            WHERE d.user_id = :uid
            ORDER BY c.doc_id, c.idx
        """),
        {"uid": user_id}).mappings().all()
    if not rows:
        return []
    docs = [tokenize(r["chunk_text"]) for r in rows]
    bm25 = BM25(docs)
    terms = tokenize(question)
    if not terms:
        return []
    hits = bm25.search(terms,top_k = top_k)
    out = []
    for pos,score in hits:
        r = rows[pos]
        snippet = r["chunk_text"]
        if len(snippet) > 200:
            snippet = snippet[:200] + "......"
        out.append({
            "doc_title": r["doc_title"],
            "chunk_idx": r["chunk_idx"],
            "score": score,
            "text_snippet": snippet
        })
    return out