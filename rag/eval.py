# -*- coding: utf-8 -*-
"""召回评测：读 评测集.json，跑出 hit@1 / hit@3

怎么跑（在 llm_gateway 目录下）：
    cd C:\\Users\\zzz\\Desktop\\code-practice\\llm_gateway
    D:\\pythen\\python.exe rag\\eval.py

它和「测试」的区别：
    pytest  问「对不对」  → 非 0 即 1
    eval    问「有多好」  → 一个百分比（hit@3）

⚠️ 评测用 mock —— hit@3 只看 sources（检索结果），跟 answer 无关。
   走 mock：不花钱、不联网、快 20 倍。
"""

import json
import os
import secrets
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

# ★ 必须在 import main 之前
os.environ["LLM_MODE"] = "mock"

HERE = Path(__file__).resolve().parent          # .../llm_gateway/rag
sys.path.insert(0, str(HERE.parent))            # .../llm_gateway

from fastapi.testclient import TestClient   # noqa: E402
from sqlalchemy import text                 # noqa: E402

import db                                   # noqa: E402
from main import app                        # noqa: E402

CLIENT = TestClient(app)
USERS = []

# ─────────────────────────── 小工具（照抄 验收_第4步.py）───────────────────────────


def make_user():
    name = "eval_" + secrets.token_hex(4)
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
        row = c.execute(
            text("SELECT id FROM users WHERE username = :u"), {"u": name}
        ).first()
    return row[0] if row else None


def clear_rl(name):
    """★ 评测要连发 16 次 ask，但限流是 10 次/60 秒 —— 每次请求前清掉计数

    不清的话第 11 次开始全是 429，你会以为检索坏了。
    """
    from ratelimit import r

    uid = uid_of(name)
    if uid is None:
        return
    keys = r.keys("rl:*" + str(uid) + ",*")
    if keys:
        r.delete(*keys)


def cleanup():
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
        print("  已清理 " + str(len(USERS)) + " 个临时用户")
    except Exception as e:
        print("  ⚠️ 清理失败：" + type(e).__name__ + ": " + str(e))


# ─────────────────────────── 你要写的部分 ───────────────────────────


def main():
    ev = json.loads((HERE / "评测集.json").read_text(encoding="utf-8"))
    corpus = HERE.parent.parent / ev["corpus_file"]
    content = corpus.read_text(encoding="utf-8")

    name, headers = make_user()
    uid = uid_of(name)

    # ① 上传语料
    #    注意：upload 接口里用的是 split_text 的默认值（500 / 80）
    #    必须和评测集里写的 max_chars / overlap 一致，否则 expect 全错位
    r = CLIENT.post(
        "/v1/rag/documents",
        headers=headers,
        json={"title": ev["corpus_title"], "content": content},
    )
    if r.status_code != 201:
        print("上传失败：" + str(r.status_code) + " " + r.text[:300])
        return
    print("语料《{}》上传成功，切成 {} 块".format(ev["corpus_file"], r.json()["chunks"]))
    print()

    # ② 13 题循环 + 统计
    #
    #    stats = {"lexical": [总题数, hit@1, hit@3], "synonym": [...]}
    #    neg_hit = 0
    #
    #    对每个 item：
    #        clear_rl(name)
    #        r = CLIENT.post("/v1/rag/ask", headers=headers,
    #                        json={"question": it["q"], "top_k": 3})
    #        got = [s["chunk_idx"] for s in r.json()["sources"]]     ← 已经是分数降序
    #        exps = set(it["expect"] 如果是数组就原样, 否则 [expect])  ← ★ expect 可能是列表
    #        h1 = bool(got) and got[0] in exps
    #        h3 = any(g in exps for g in got)
    #        累加 + 打一行表
    #
    #    对每个 negatives：
    #        clear_rl(name)
    #        打 ask
    #        sources 非空 → neg_hit += 1        ← 只看 sources，不看 answer
    #
    # ③ 打印汇总：分 kind 两档的 hit@1 / hit@3 + 负样本命中数
    stats = {"lexical": [0,0,0], "synonym": [0,0,0]}
    neg_hit = 0
    for i,it in enumerate(ev["items"],1):
        clear_rl(name)
        r = CLIENT.post("/v1/rag/ask", headers= headers,
                        json={"question": it["q"], "top_k":3})
        got = [s["chunk_idx"] for s in r.json()["sources"]] 
        exp = it["expect"]
        exps = set(exp if isinstance(exp, list) else [exp])

        h1 = bool(got) and got[0] in exps
        h3 = any(g in exps for g in got)

        k = it["kind"]
        stats[k][0] += 1
        stats[k][1] += h1
        stats[k][2] += h3
        
        print("{:>2} {:<8} {:<26} {:>8} {:14} {} {}".format(
            i,k,it["q"],str(exp),str(got),
            "✅" if h1 else "❌", "✅" if h3 else "❌"
        ))

    for q in ev["negatives"]:
        clear_rl(name)
        r = CLIENT.post("/v1/rag/ask",headers=headers,
                        json={"question": q, "top_k": 3})
        if r.json()["sources"]:
            neg_hit += 1

    print()
    for k in ("lexical", "synonym"):
        n, h1, h3 = stats[k]
        if n:
            print("{:<8} {:>2} 题   hit@1 = {}/{} ({}%)   hit@3 = {}/{} ({}%)".format(
                k, n, h1, n, round(100.0 * h1 / n), h3, n, round(100.0 * h3 / n)))
    print("负样本 {} 题：误命中 {} 个".format(len(ev["negatives"]), neg_hit))

cleanup()


if __name__ == "__main__":
    try:
        main()
    finally:
        cleanup()
