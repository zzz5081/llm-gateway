# -*- coding: utf-8 -*-
"""评测集自检：标注对不对、kind 标得对不对、负样本干净不干净

怎么跑（在 llm_gateway 目录下）：
    cd C:\\Users\\zzz\\Desktop\\code-practice\\llm_gateway
    D:\\pythen\\python.exe rag\\评测集自检.py

它【不跑检索】—— 只看块内容和词的分布。
跑检索来验证标注 = 循环论证（标注就成了"检索说它对"，评测也就白做了）。
"""

import json
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from rag.splitter import split_text  # noqa: E402
from rag.tokenizer import tokenize  # noqa: E402


def main():
    ev_path = HERE / "评测集.json"
    ev = json.loads(ev_path.read_text(encoding="utf-8"))

    corpus = HERE.parent.parent / ev["corpus_file"]
    if not corpus.exists():
        print("[错误] 找不到语料：" + str(corpus))
        sys.exit(2)

    text = corpus.read_text(encoding="utf-8")
    chunks = split_text(text, max_chars=ev["max_chars"], overlap=ev["overlap"])
    ctoks = [set(tokenize(c)) for c in chunks]
    doc_toks = set(tokenize(text))
    N = len(chunks)

    bad = []
    print("=" * 78)
    print("评测集自检 · 语料《{}》 {} 字 → {} 块 (max_chars={} overlap={})".format(
        ev["corpus_file"], len(text), N, ev["max_chars"], ev["overlap"]))
    print("=" * 78)

    for i, it in enumerate(ev["items"], 1):
        q = it["q"]
        exp = it["expect"]
        kind = it.get("kind", "?")
        exps = exp if isinstance(exp, list) else [exp]
        terms = tokenize(q)

        hit = [t for t in terms if any(t in ctoks[e] for e in exps if 0 <= e < N)]

        if not q.strip():
            bad.append("#{} 问题为空".format(i))
        if not all(0 <= e < N for e in exps):
            bad.append("#{} expect={} 超出范围 0..{}".format(i, exp, N - 1))
        if kind == "lexical" and not hit:
            bad.append("#{} 标了 lexical，但目标块里一个问题词都没有 → BM25 必给 0 分".format(i))
        if kind == "synonym" and hit:
            bad.append("#{} 标了 synonym，却命中了 {} → 应改成 lexical".format(i, hit))

        print()
        print("{:>2}. [{}] {}".format(i, kind, q))
        print("    expect = {}   命中词 = {}".format(exp, hit))
        for e in exps:
            if 0 <= e < N:
                print("    块{}: {}…".format(e, chunks[e].replace("\n", " ")[:66]))

    print()
    print("=" * 78)
    print("负样本（应该一个词都命中不了整份文档）")
    print("=" * 78)
    for q in ev["negatives"]:
        terms = tokenize(q)
        hit = [t for t in terms if t in doc_toks]
        if hit:
            bad.append("负样本「{}」命中了文档里的词 {} → 换个真正不沾边的话题".format(q, hit))
        print("  {:<14} 词={}  命中={}".format(q, terms, hit))

    print()
    print("=" * 78)
    covered = set()
    for it in ev["items"]:
        e = it["expect"]
        for x in (e if isinstance(e, list) else [e]):
            covered.add(x)
    print("块覆盖：被覆盖 {}，没被覆盖 {}".format(
        sorted(covered), sorted(set(range(N)) - covered)))

    n_lex = sum(1 for x in ev["items"] if x.get("kind") == "lexical")
    n_syn = sum(1 for x in ev["items"] if x.get("kind") == "synonym")
    print("题量：lexical {} + synonym {} = {} 题，负样本 {} 个".format(
        n_lex, n_syn, len(ev["items"]), len(ev["negatives"])))
    print()

    if bad:
        print("❌ 发现 {} 个问题：".format(len(bad)))
        for b in bad:
            print("   · " + b)
        sys.exit(1)

    print("✅ 自检全过")
    sys.exit(0)


if __name__ == "__main__":
    main()
