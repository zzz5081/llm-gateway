# -*- coding: utf-8 -*-
"""RAG 第 4 步验收：POST /v1/rag/ask 检索接口

怎么跑（在 llm_gateway 目录下）：
    cd C:\\Users\\zzz\\Desktop\\code-practice\\llm_gateway
    D:\\pythen\\python.exe rag\\验收_第4步.py

独立第三方检查：不走他写的 pytest，直接打接口 + 直接查库。
会自己建临时用户、自己清理干净。
"""

import os
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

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
    name = "askchk_" + secrets.token_hex(4)
    USERS.append(name)
    pw = "test12345"
    r = CLIENT.post("/auth/register", json={"username": name, "password": pw})
    if r.status_code != 201:
        raise RuntimeError("注册失败 " + str(r.status_code) + " " + r.text)
    r = CLIENT.post("/auth/login", json={"username": name, "password": pw})
    if r.status_code != 200:
        raise RuntimeError("登录失败 " + str(r.status_code) + " " + r.text)
    return name, {"Authorization": "Bearer " + r.json()["access_token"]}


def uid_of(name):
    with db.engine.connect() as c:
        row = c.execute(text("SELECT id FROM users WHERE username = :u"), {"u": name}).first()
        return row[0] if row else None


def clear_rl(name):
    from ratelimit import r

    uid = uid_of(name)
    if uid is None:
        return
    keys = r.keys("rl:*" + str(uid) + ",*")
    if keys:
        r.delete(*keys)


# 两篇内容完全不重叠的文档，用来验证「检索到的是对的那一篇」
DOC_RAG = (
    "检索增强生成是一种把外部知识接入大模型的方法。\n\n"
    "它最大的好处是知识可以随时更新，不用重新训练模型。\n\n"
    "另一个好处是答案可以附上出处，用户能自己核对。"
)
DOC_SPLIT = (
    "切分是把一篇长文档切成若干个小块。切得太碎会丢上下文，切得太大又检索不准。\n\n"
    "分词是把中文句子切成一个个词，因为中文没有空格，不切词就没法算相关性。\n\n"
    "分词之前要先去掉标点符号和空白字符。"
)


def main():
    section("准备：建三个临时用户")

    try:
        n_a, h_a = make_user()        # 有文档
        n_b, h_b = make_user()        # 没文档（测越权 + 无命中）
        n_c, h_c = make_user()        # 专门测限流
        ok("P1  注册 + 登录三个临时用户", True)
    except Exception as e:
        ok("P1  注册 + 登录三个临时用户", False, str(e))
        summary()
        return

    clear_rl(n_c)

    section("一、鉴权与参数校验")

    def a1():
        r = CLIENT.post("/v1/rag/ask", json={"question": "你好"})
        return r.status_code == 401, "没 token 应该 401，实际 " + str(r.status_code)

    def a2():
        r = CLIENT.post("/v1/rag/ask", headers=h_a, json={"question": "   \n  "})
        return r.status_code == 400, (
            "纯空白 question 应该 400，实际 " + str(r.status_code) + " " + r.text[:120]
        )

    def a3():
        r = CLIENT.post("/v1/rag/ask", headers=h_a, json={"question": ""})
        return r.status_code == 400, (
            "空字符串 question 应该 400，实际 " + str(r.status_code) + " " + r.text[:120]
        )

    def a5():
        r = CLIENT.post("/v1/rag/ask", headers=h_a, json={})
        return r.status_code == 422, "缺 question 应该 422，实际 " + str(r.status_code)

    def a6():
        r1 = CLIENT.post("/v1/rag/ask", headers=h_a, json={"question": "测试", "top_k": 0})
        r2 = CLIENT.post("/v1/rag/ask", headers=h_a, json={"question": "测试", "top_k": 99})
        return (r1.status_code == 422 and r2.status_code == 422), (
            "top_k=0 和 top_k=99 都应该 422，实际 " + str(r1.status_code) + " / " + str(r2.status_code)
        )

    def a7():
        r = CLIENT.post("/v1/rag/ask", headers=h_a, json={"question": "测试", "top_k": "abc"})
        return r.status_code == 422, "top_k 类型错应该 422，实际 " + str(r.status_code)

    guard("A1 没带 token → 401", a1)
    guard("A2 纯空白 question → 400", a2)
    guard("A3 空字符串 question → 400", a3)
    guard("A5 缺 question 字段 → 422", a5)
    guard("A6 top_k 越界（0 / 99）→ 422", a6)
    guard("A7 top_k 类型错 → 422", a7)

    section("二、上传两篇文档")

    def b0():
        r1 = CLIENT.post(
            "/v1/rag/documents", headers=h_a, json={"title": "RAG 入门", "content": DOC_RAG}
        )
        r2 = CLIENT.post(
            "/v1/rag/documents", headers=h_a, json={"title": "切分与分词", "content": DOC_SPLIT}
        )
        if r1.status_code != 201 or r2.status_code != 201:
            return False, "上传失败 " + str(r1.status_code) + " / " + str(r2.status_code)
        return True, ""

    guard("B0 两篇文档上传成功（201）", b0)

    clear_rl(n_a)

    section("三、检索正确性")

    holder = {}

    def c1():
        r = CLIENT.post(
            "/v1/rag/ask", headers=h_a, json={"question": "为什么要分词", "top_k": 3}
        )
        if r.status_code != 200:
            return False, "应该 200，实际 " + str(r.status_code) + " " + r.text[:200]
        j = r.json()
        if not isinstance(j.get("sources"), list) or not j["sources"]:
            return False, "sources 应该有内容，实际 " + str(j.get("sources"))[:200]
        holder["j"] = j
        return True, ""

    guard("C1 「为什么要分词」→ 200 且有 sources", c1)

    def c2():
        j = holder.get("j")
        if not j:
            return False, "先修 C1"
        top = j["sources"][0]
        return top.get("doc_title") == "切分与分词", (
            "top1 应该是「切分与分词」，实际 " + repr(top.get("doc_title"))
            + "（说明检索定位错了，或者索引内容和下标对不上）"
        )

    def c3():
        j = holder.get("j")
        if not j:
            return False, "先修 C1"
        need = {"doc_title", "chunk_idx", "score", "text_snippet"}
        missing = [k for k in need if k not in j["sources"][0]]
        return not missing, "sources 项缺字段 " + repr(missing) + "，实际 " + repr(j["sources"][0])[:200]

    def c4():
        j = holder.get("j")
        if not j:
            return False, "先修 C1"
        bad = [s for s in j["sources"] if not (s.get("score", 0) > 0)]
        return not bad, "sources 里出现了非正分：" + repr(bad)[:200]

    def c5():
        j = holder.get("j")
        if not j:
            return False, "先修 C1"
        return len(j["sources"]) <= 3, "top_k=3 却返回 " + str(len(j["sources"])) + " 条"

    def c6():
        j = holder.get("j")
        if not j:
            return False, "先修 C1"
        longs = [s for s in j["sources"] if len(s.get("text_snippet", "")) > 210]
        return not longs, (
            "text_snippet 应该截断到 200 字左右，实际最长 "
            + str(max(len(s.get("text_snippet", "")) for s in j["sources"]))
        )

    def c7():
        j = holder.get("j")
        if not j:
            return False, "先修 C1"
        a = j.get("answer", "")
        return isinstance(a, str) and len(a) > 0, "answer 应该是非空字符串，实际 " + repr(a)[:120]

    guard("C2 top1 命中正确的文档（切分与分词）", c2)
    guard("C3 sources 项四个字段齐", c3)
    guard("C4 sources 里没有非正分", c4)
    guard("C5 返回条数 <= top_k", c5)
    guard("C6 text_snippet 已截断（<= 210 字）", c6)
    guard("C7 answer 非空", c7)

    section("四、越权与无命中")

    def d1():
        r = CLIENT.post("/v1/rag/ask", headers=h_b, json={"question": "为什么要分词", "top_k": 3})
        if r.status_code != 200:
            return False, "应该 200（用户 B 没文档，但不是错误），实际 " + str(r.status_code)
        j = r.json()
        return j["sources"] == [], (
            "用户 B 检索到了别人的文档（越权）：" + repr(j["sources"])[:250]
        )

    def d2():
        r = CLIENT.post("/v1/rag/ask", headers=h_b, json={"question": "为什么要分词", "top_k": 3})
        j = r.json()
        a = j.get("answer", "")
        return len(a) > 0, "无命中时 answer 也要有说明，实际 " + repr(a)[:120]

    guard("D1 用户 B 检索不到用户 A 的文档（越权）", d1)
    guard("D2 无命中时 answer 有说明", d2)

    def d3():
        # D1 是弱检查：B 一篇文档都没有，"没有文档"和"被过滤掉"看起来一样。
        # 这里让 B 也有文档，再问一个【A 的文档才有的关键词】——
        # 如果过滤生效，B 只能拿到自己的块（或空），绝不可能出现 A 的标题。
        DOC_B = "今天食堂的菜有点咸，米饭还行。明天想去打篮球。"
        r0 = CLIENT.post(
            "/v1/rag/documents", headers=h_b, json={"title": "B的随手笔记", "content": DOC_B}
        )
        if r0.status_code != 201:
            return False, "B 上传自己的文档失败 " + str(r0.status_code)
        r = CLIENT.post(
            "/v1/rag/ask", headers=h_b, json={"question": "为什么要分词 重新训练模型", "top_k": 5}
        )
        if r.status_code != 200:
            return False, "应该 200，实际 " + str(r.status_code)
        titles = [s.get("doc_title") for s in r.json()["sources"]]
        leaked = [t for t in titles if t in ("RAG 入门", "切分与分词")]
        return not leaked, (
            "用户 B 检索到了用户 A 的文档（越权）：" + repr(leaked)
            + "；B 实际拿到的来源 = " + repr(titles)
        )

    guard("D3 B 有自己的文档时，仍检索不到 A 的（强越权检查）", d3)

    section("五、限流")

    def e1():
        clear_rl(n_c)
        codes = []
        for _ in range(15):
            r = CLIENT.post(
                "/v1/rag/ask", headers=h_c, json={"question": "随便问问", "top_k": 3}
            )
            codes.append(r.status_code)
            if r.status_code == 429:
                return True, ""
        return False, (
            "连发 15 次都没出现 429 —— 限流没接上。状态码序列：" + repr(codes)
        )

    guard("E1 连续提问会触发 429", e1)

    section("六、生成 + 记账（接 DeepSeek 之后新增）")

    def count_calls(name):
        with db.engine.connect() as c:
            return c.execute(
                text(
                    "SELECT COUNT(*) FROM api_calls WHERE user_id = "
                    "(SELECT id FROM users WHERE username = :u)"
                ),
                {"u": name},
            ).scalar()

    def f1():
        clear_rl(n_a)
        before = count_calls(n_a)
        r = CLIENT.post(
            "/v1/rag/ask", headers=h_a, json={"question": "为什么要分词", "top_k": 3}
        )
        if r.status_code != 200:
            return False, "提问失败 " + str(r.status_code) + " " + r.text[:150]
        after = count_calls(n_a)
        if after != before + 1:
            return False, (
                "有命中并调了 LLM，api_calls 应该 +1，实际 "
                + str(before) + " -> " + str(after)
            )
        with db.engine.connect() as c:
            row = c.execute(
                text(
                    "SELECT model, prompt_tokens, completion_tokens, status "
                    "FROM api_calls WHERE user_id = "
                    "(SELECT id FROM users WHERE username = :u) "
                    "ORDER BY id DESC LIMIT 1"
                ),
                {"u": n_a},
            ).first()
        if row[0] != "deepseek-chat":
            return False, "记账的 model 应该是 deepseek-chat，实际 " + repr(row[0])
        if not row[1] or row[1] <= 0:
            return False, "prompt_tokens 应该 > 0，实际 " + repr(row[1])
        if row[3] != "success":
            return False, "status 应该是 success，实际 " + repr(row[3])
        return True, ""

    def f2():
        clear_rl(n_a)
        r = CLIENT.post(
            "/v1/rag/ask", headers=h_a, json={"question": "为什么要分词", "top_k": 3}
        )
        if r.status_code != 200:
            return False, "提问失败 " + str(r.status_code)
        a = r.json().get("answer", "")
        if "生成服务暂时不可用" in a:
            return False, "走了降级分支 —— 说明 generate_answer 抛异常了（看看日志）"
        return len(a) > 10, "answer 太短，没真的生成：" + repr(a)[:80]

    def f3():
        clear_rl(n_b)
        before = count_calls(n_b)
        r = CLIENT.post(
            "/v1/rag/ask", headers=h_b, json={"question": "完全无关的zzz词汇", "top_k": 3}
        )
        if r.status_code != 200:
            return False, "应该 200，实际 " + str(r.status_code)
        after = count_calls(n_b)
        return after == before, (
            "无命中时不该记账（没调 LLM 就没有 token 消耗），实际 "
            + str(before) + " -> " + str(after)
        )

    guard("F1 有命中 → 调 LLM 并在 api_calls 记一条（model=deepseek-chat）", f1)
    guard("F2 有命中时走的是生成分支，不是降级分支", f2)
    guard("F3 无命中时不记账", f3)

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
        print("  ⚠️ 清理失败（需手动删）：" + type(e).__name__ + ": " + str(e))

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
    print("  ✅ 全绿。检索接口通了 —— 贴给我 review，然后 commit。")
    sys.exit(0)


if __name__ == "__main__":
    main()
