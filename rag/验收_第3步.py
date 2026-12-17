# -*- coding: utf-8 -*-
"""RAG 第 3 步验收：建表 + 上传接口 + 列表接口

这不是他的 pytest，是【独立的第三方检查】：
  不走他写的测试，直接打接口 + 直接查库。

怎么跑（在 llm_gateway 目录下）：
    cd C:\\Users\\zzz\\Desktop\\code-practice\\llm_gateway
    D:\\pythen\\python.exe rag\\验收_第3步.py

它会自己建临时用户、自己清理干净，不会留下垃圾数据。
"""

import os
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# LLM_MODE 必须在 import main 之前设好（和 conftest 同一个道理）
os.environ["LLM_MODE"] = "mock"

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))          # llm_gateway/

from fastapi.testclient import TestClient   # noqa: E402
import secrets                              # noqa: E402
from sqlalchemy import text                 # noqa: E402

import db                                   # noqa: E402
from main import app                        # noqa: E402

CLIENT = TestClient(app)
FAILS = []
CHECKS = [0]
USERS = []


def ok(name, cond, detail=""):
    CHECKS[0] += 1
    if cond:
        print("  [PASS] " + name)
    else:
        print("  [FAIL] " + name)
        if detail:
            print("         " + str(detail))
        FAILS.append(name)


def guard(name, fn):
    try:
        cond, detail = fn()
    except Exception as e:
        cond, detail = False, "抛异常 " + type(e).__name__ + ": " + str(e)
    ok(name, cond, detail)


def section(t):
    print("")
    print("=" * 68)
    print(t)
    print("=" * 68)


def make_user():
    name = "ragchk_" + secrets.token_hex(4)
    USERS.append(name)
    pw = "test12345"
    r = CLIENT.post("/auth/register", json={"username": name, "password": pw})
    if r.status_code != 201:
        raise RuntimeError("注册失败 " + str(r.status_code) + " " + r.text)
    r = CLIENT.post("/auth/login", json={"username": name, "password": pw})
    if r.status_code != 200:
        raise RuntimeError("登录失败 " + str(r.status_code) + " " + r.text)
    tok = r.json()["access_token"]
    return name, {"Authorization": "Bearer " + tok}


def uid_of(name):
    with db.engine.connect() as c:
        row = c.execute(text("SELECT id FROM users WHERE username = :u"), {"u": name}).first()
        return row[0] if row else None


def clear_rl(name):
    from ratelimit import r

    uid = uid_of(name)
    if uid is None:
        return
    keys = r.keys("rl:" + str(uid) + ",*")
    if keys:
        r.delete(*keys)


def rows(sql, **kw):
    with db.engine.connect() as c:
        return c.execute(text(sql), kw).fetchall()


# 一段有段落结构的长文本，够切出多块
DOC = (
    "检索增强生成是一种把外部知识接入大模型的方法。它先从文档库里找出与问题最相关的片段。\n\n"
    "第一个好处是知识可以随时更新，不用重新训练模型。第二个好处是答案可以附上出处。\n\n"
    "实践中最大的难点是切分：切得太碎会丢上下文，切得太大又检索不准。\n\n"
    "切分之后还要分词，因为中文没有空格，不切词就没法算相关性。\n\n"
    "最后是打分：给每个候选块算一个相关度，按分数排前几名交给模型。"
)


def main():
    section("准备：建两个临时用户")

    try:
        n1, h1 = make_user()
        n2, h2 = make_user()
        ok("P1  注册 + 登录两个临时用户", True)
    except Exception as e:
        ok("P1  注册 + 登录两个临时用户", False, str(e))
        summary()
        return

    id1, id2 = uid_of(n1), uid_of(n2)
    clear_rl(n1)
    clear_rl(n2)

    section("一、鉴权")

    def a1():
        r = CLIENT.post("/v1/rag/documents", json={"title": "t", "content": "你好"})
        return r.status_code == 401, "没带 token 应该 401，实际 " + str(r.status_code)

    def a2():
        # ⚠️ 必须带 token：FastAPI 先解析依赖（鉴权）再校验请求体，
        #    不带 token 时永远是 401，测不到 422
        r = CLIENT.post("/v1/rag/documents", headers=h1, json={"title": "t"})
        return r.status_code == 422, "缺 content 应该 422，实际 " + str(r.status_code)

    def a3():
        r = CLIENT.post(
            "/v1/rag/documents", headers=h1, json={"title": "t", "content": "   \n\t  "}
        )
        return r.status_code == 400, (
            "纯空白 content 应该 400（不是 201 也不是 422），实际 "
            + str(r.status_code) + " " + r.text[:120]
        )

    guard("A1 没带 token → 401", a1)
    guard("A2 缺 content → 422", a2)
    guard("A3 纯空白 content → 400", a3)

    section("二、上传成功 + 入库正确")

    holder = {}

    def b1():
        r = CLIENT.post(
            "/v1/rag/documents", headers=h1, json={"title": "RAG 入门", "content": DOC}
        )
        if r.status_code != 201:
            return False, "应该 201，实际 " + str(r.status_code) + " " + r.text[:200]
        j = r.json()
        if "doc_id" not in j or "chunks" not in j:
            return False, "返回体缺 doc_id 或 chunks：" + str(j)
        if not isinstance(j["chunks"], int) or j["chunks"] < 1:
            return False, "chunks 应该是 >=1 的整数，实际 " + repr(j["chunks"])
        holder["doc_id"] = j["doc_id"]
        holder["chunks"] = j["chunks"]
        return True, ""

    guard("B1 上传返回 201 + {doc_id, chunks}", b1)

    if "doc_id" not in holder:
        summary()
        return

    doc_id = holder["doc_id"]
    n_chunks = holder["chunks"]

    def b2():
        rs = rows(
            "SELECT user_id, title, content FROM documents WHERE id = :d", d=doc_id
        )
        if not rs:
            return False, "documents 表里查不到 id=" + str(doc_id) + " 这一行"
        uid, title, content = rs[0]
        if uid != id1:
            return False, "user_id 应该是 " + str(id1) + "（从 token 来的），实际 " + str(uid)
        if title != "RAG 入门":
            return False, "title 存错了：" + repr(title)
        if content.strip() != DOC.strip():
            return False, "content 存错了（长度 " + str(len(content)) + " vs 原文 " + str(len(DOC)) + "）"
        return True, ""

    def b3():
        rs = rows("SELECT COUNT(*) FROM chunks WHERE doc_id = :d", d=doc_id)
        cnt = rs[0][0]
        return cnt == n_chunks, (
            "chunks 表里 " + str(cnt) + " 行，接口返回的是 " + str(n_chunks) + " 块 —— 必须一致"
        )

    def b4():
        rs = rows("SELECT idx FROM chunks WHERE doc_id = :d ORDER BY idx", d=doc_id)
        idxs = [r[0] for r in rs]
        return idxs == list(range(len(idxs))), (
            "idx 必须是从 0 开始连续的整数，实际 " + repr(idxs[:20])
        )

    def b5():
        rs = rows("SELECT idx, text FROM chunks WHERE doc_id = :d ORDER BY idx", d=doc_id)
        if not rs:
            return False, "查不到任何块"
        joined = "".join(t for _, t in rs)
        # 用字符计数比，而不是「这个字在不在」—— 后者查不出重复字符被吞掉
        from collections import Counter

        want = Counter(ch for ch in DOC if not ch.isspace())
        got = Counter(ch for ch in joined if not ch.isspace())
        missing = want - got
        if missing:
            sample = "".join(list(missing.elements())[:20])
            return False, (
                "按 idx 拼回去之后丢了 " + str(sum(missing.values())) + " 个字符，例如 " + repr(sample)
            )
        return True, ""

    def b6():
        rs = rows(
            "SELECT COUNT(*) FROM chunks WHERE doc_id = :d AND LENGTH(text) = 0", d=doc_id
        )
        return rs[0][0] == 0, "有 " + str(rs[0][0]) + " 个空块（空块会污染检索）"

    guard("B2 documents 行正确（user_id 来自 token）", b2)
    guard("B3 chunks 行数 == 返回的块数", b3)
    guard("B4 idx 从 0 连续", b4)
    guard("B5 按 idx 拼回去不丢字", b5)
    guard("B6 没有空块", b6)

    section("三、列表接口 + 隔离")

    def c1():
        r = CLIENT.get("/v1/rag/documents", headers=h1)
        if r.status_code != 200:
            return False, "应该 200，实际 " + str(r.status_code) + " " + r.text[:150]
        j = r.json()
        if not isinstance(j, list):
            return False, "应该返回列表，实际 " + type(j).__name__
        mine = [x for x in j if x.get("id") == doc_id]
        if not mine:
            return False, "列表里找不到刚上传的 id=" + str(doc_id)
        item = mine[0]
        for k in ("id", "title", "chunk_count", "created_at"):
            if k not in item:
                return False, "返回项缺字段 " + k + "：" + str(item)
        if item["chunk_count"] != n_chunks:
            return False, (
                "chunk_count 应该是 " + str(n_chunks) + "，实际 " + repr(item["chunk_count"])
            )
        return True, ""

    def c2():
        r = CLIENT.get("/v1/rag/documents", headers=h2)
        if r.status_code != 200:
            return False, "应该 200，实际 " + str(r.status_code)
        j = r.json()
        leaked = [x for x in j if x.get("id") == doc_id]
        return not leaked, "用户 2 看到了用户 1 的文档（越权）：" + str(leaked)[:200]

    def c3():
        r = CLIENT.get("/v1/rag/documents")
        return r.status_code == 401, "没带 token 应该 401，实际 " + str(r.status_code)

    guard("C1 列表返回我的文档 + 四个字段齐", c1)
    guard("C2 别人的文档看不到（越权检查）", c2)
    guard("C3 列表不带 token → 401", c3)

    section("四、限流")

    def d1():
        clear_rl(n2)
        codes = []
        hit429 = False
        for _ in range(15):
            r = CLIENT.post(
                "/v1/rag/documents",
                headers=h2,
                json={"title": "x", "content": "限流测试用的一小段文字。"},
            )
            codes.append(r.status_code)
            if r.status_code == 429:
                hit429 = True
                break
        return hit429, (
            "连发 15 次都没出现 429 —— 限流没接上。状态码序列：" + repr(codes)
        )

    guard("D1 连续上传会触发 429", d1)

    summary()


def summary():
    section("清理临时数据")
    try:
        with db.engine.begin() as c:
            for name in USERS:
                c.execute(
                    text(
                        "DELETE FROM chunks WHERE doc_id IN "
                        "(SELECT id FROM documents WHERE user_id = "
                        "(SELECT id FROM users WHERE username = :u))"
                    ),
                    {"u": name},
                )
                c.execute(
                    text(
                        "DELETE FROM documents WHERE user_id = "
                        "(SELECT id FROM users WHERE username = :u)"
                    ),
                    {"u": name},
                )
                c.execute(
                    text(
                        "DELETE FROM api_calls WHERE user_id = "
                        "(SELECT id FROM users WHERE username = :u)"
                    ),
                    {"u": name},
                )
                c.execute(text("DELETE FROM users WHERE username = :u"), {"u": name})
        print("  已清理 " + str(len(USERS)) + " 个临时用户及其数据")
    except Exception as e:
        print("  ⚠️ 清理失败（需要手动删）：" + type(e).__name__ + ": " + str(e))

    section("汇总")
    total = CHECKS[0]
    passed = total - len(FAILS)
    print("  通过 " + str(passed) + " / " + str(total))
    if FAILS:
        print("")
        print("  没过的是：")
        for f in FAILS:
            print("    · " + f)
        sys.exit(1)
    print("")
    print("  ✅ 全绿。建表 + 上传 + 列表 + 限流都对。")
    sys.exit(0)


if __name__ == "__main__":
    main()
