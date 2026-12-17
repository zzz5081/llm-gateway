from collections import Counter

from sqlalchemy import text

from db import engine

import routers.rag

def _uid_of(client, headers):
    """新用户刚注册，用它当锚点查数据"""
    return client.get("/auth/me", headers=headers).json()["id"]


def _one(sql, **params):
    """只想要一个数（COUNT / SUM）"""
    with engine.connect() as conn:
        return conn.execute(text(sql), params).scalar()


def _rows(sql, **params):
    """想要多行"""
    with engine.connect() as conn:
        return conn.execute(text(sql), params).fetchall()
    
def test_upload_creates_chunks(client,auth_user):
    uid = _uid_of(client, auth_user["headers"])
    assert _one("SELECT COUNT(*) FROM documents WHERE user_id = :u",u=uid) == 0
    r1 = client.post("/v1/rag/documents",json={"title": "rag测试","content":"1312你好",},headers=auth_user["headers"])
    assert r1.status_code == 201,r1.text
    body = r1.json()
    assert _one("SELECT COUNT(*) FROM documents WHERE user_id = :u", u=uid) == 1
    assert _one("SELECT COUNT(*) FROM chunks WHERE doc_id = :d", d=body["doc_id"]) == body["chunks"]
    assert body["chunks"] >= 1

def test_chunks_rebuild_original(client,auth_user):
    content = "第一段内容。\n\n第二段内容，讲点别的。\n\n第三段，再讲一点。"

    r1 = client.post("/v1/rag/documents",json={"title": "重建测试","content":content,},headers=auth_user["headers"])
    assert r1.status_code == 201, r1.text
    doc_id = r1.json()["doc_id"]
    rows = _rows(
    "SELECT idx, text FROM chunks WHERE doc_id = :d ORDER BY idx",
    d=doc_id
)
    assert rows,"一篇文章至少有一块"
    assert [row[0] for row in rows] == list(range(len(rows)))
    joined = "".join(row[1] for row in rows)
    want = Counter(ch for ch in content if not ch.isspace())
    got = Counter(ch for ch in joined if not ch.isspace())
    assert want - got == Counter(),"有字符没入库"

def test_upload_empty_content(client,auth_user):
    r1 = client.post("/v1/rag/documents",json={"title":"rag测试1","content":""},headers=auth_user["headers"])
    assert r1.status_code == 400
    r2 = client.post("/v1/rag/documents",json={"title":"rag测试1","content":"   "},headers=auth_user["headers"])
    assert r2.status_code == 400

def test_list_only_mine(client,auth_user,make_user):
    u1 = _uid_of(client,auth_user["headers"])
    u2 = make_user()
    r1 = client.post("/v1/rag/documents",json={"title": "u1专属","content":"u1u1u1u1u"}, headers=auth_user["headers"])
    doc_id = r1.json()["doc_id"]
    r = client.get("/v1/rag/documents",headers=u2["headers"])
    assert r.status_code == 200
    assert doc_id not in [item["id"] for item in r.json()]

def test_ask_requires_token(client):
    r = client.post("/v1/rag/ask",json={"question":"没有token"})
    assert r.status_code == 401

def test_ask_empty_question(client,auth_user):
    r = client.post("/v1/rag/ask",json={"question":""},headers=auth_user["headers"])
    assert r.status_code == 400

def test_ask_returns_sources(client,auth_user):
    doc = (
        "第一段讲检索增强生成把外部知识接入大模型的方法。" * 25
        + "\n\n独门暗号：这是只在这一段出现的词。\n\n"
        + "第三段讲切分与分词的基本原理和做法。" * 25
    )
    r1 = client.post("/v1/rag/documents",json={"title": "测试","content":doc},headers=auth_user["headers"])
    assert r1.status_code == 201, r1.text
    assert r1.json()["chunks"] > 1,"这篇文章必须切成多块，否则测不出东西"
    r = client.post("/v1/rag/ask",json={"question":"独门暗号"},headers=auth_user["headers"])
    assert r.status_code == 200
    src = r.json()["sources"]
    assert src,"应该有命中"

    top = src[0]
    assert "独门暗号" in top["text_snippet"],"top1 应该是含暗号的那一块"
    assert top["doc_title"] == "测试"

def test_ask_no_hit_sources_empty(client,auth_user):
    r = client.post("/v1/rag/ask",json={"question":"rag"},headers=auth_user["headers"])
    assert r.status_code == 200
    assert r.json()["sources"] == []

def test_ask_llm_down_degrades(client,auth_user,monkeypatch):
    r1 = client.post("/v1/rag/documents",headers=auth_user["headers"],json={"title": "T", "content": "分词是把中文句子切成一个个词。"},)
    assert r1.status_code == 201,r1.text
    def boom(*arg,**kwargs):
        raise RuntimeError("模拟deepseek挂了")
    monkeypatch.setattr(routers.rag,"generate_answer",boom)
    r = client.post("/v1/rag/ask",headers=auth_user["headers"],json={"question":"分词的意义"},)
    assert r.status_code == 200, "生成挂了要降级，不能500"
    j = r.json()
    assert "生成服务暂时不可用" in j["answer"]
    assert j["sources"],"降级了也要把检索结果给客户"

def test_ask_isolated(client,auth_user,make_user):
    r1 = client.post("/v1/rag/documents",headers=auth_user["headers"],json={"title":"睡眠","content":"睡觉不可用吃饭"},)
    assert r1.status_code == 201,r1.text
    r = client.post("/v1/rag/ask",headers=make_user()["headers"],json={"question":"睡觉"})
    assert r.json()["sources"] == []

def test_ask_no_hit_with_docs(client,auth_user):
    r1 = client.post("/v1/rag/documents",headers=auth_user["headers"],json={"title":"rag测试","content":"rag可以帮助ai减少幻觉"})
    assert r1.status_code == 201,r1.text
    r = client.post("/v1/rag/ask",headers=auth_user["headers"],json={"question":"怎么提升睡眠质量"})
    assert r.status_code == 200
    assert r.json()["sources"] == []