# -*- coding: utf-8 -*-
"""k1 / b 参数扫描 —— 调 BM25 的两个参数，看 hit@3 会不会变

★ 这个实验【不改切分】，所以评测集里的 expect 全部仍然有效。
   （改 max_chars 就会让 expect 失效，要重新标注）

怎么跑（在 llm_gateway 目录下）：
    cd C:\\Users\\zzz\\Desktop\\code-practice\\llm_gateway
    D:\\pythen\\python.exe rag\\eval_params.py

直接调 BM25，不走 HTTP —— 所以不用建用户、不用清限流，很快。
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
from rag.bm25 import BM25  # noqa: E402


def hit_rates(m, items, top_k=3):
    """返回 (hit@1, hit@3, 题数)"""
    h1 = h3 = 0
    for it in items:
        exp = it["expect"]
        exps = set(exp if isinstance(exp, list) else [exp])
        got = [i for i, _ in m.search(tokenize(it["q"]), top_k=top_k)]
        if got and got[0] in exps:
            h1 += 1
        if any(g in exps for g in got):
            h3 += 1
    return h1, h3, len(items)


def main():
    ev = json.loads((HERE / "评测集.json").read_text(encoding="utf-8"))
    corpus = HERE.parent.parent / ev["corpus_file"]
    text = corpus.read_text(encoding="utf-8")
    chunks = split_text(text, max_chars=ev["max_chars"], overlap=ev["overlap"])
    docs = [tokenize(c) for c in chunks]

    lex = [x for x in ev["items"] if x.get("kind") == "lexical"]
    syn = [x for x in ev["items"] if x.get("kind") == "synonym"]

    print("语料 {} 字 → {} 块   lexical {} 题 / synonym {} 题".format(
        len(text), len(chunks), len(lex), len(syn)))
    print()
    print("  k1     b   |  lexical hit@1  hit@3  |  synonym hit@3 | 备注")
    print("  " + "-" * 68)

    best = None
    for k1 in (0.9, 1.2, 1.5,2.0, 3.0):
        for b in (0.0, 0.5, 0.75, 1.0):
            m = BM25(docs, k1=k1, b=b)
            h1, h3, n = hit_rates(m, lex)
            _, s3, sn = hit_rates(m, syn)
            note = "← 默认" if (k1 == 1.5 and b == 0.75) else ""
            print("  {:<5} {:<5} |    {}/{}      {}/{}    |      {}/{}      |  {}".format(
                k1, b, h1, n, h3, n, s3, sn, note))
            if best is None or (h3, h1) > (best[0], best[1]):
                best = (h3, h1, k1, b)

    print()
    print("最好的一组：k1={} b={}   hit@3={}/{}  hit@1={}/{}".format(
        best[2], best[3], best[0], len(lex), best[1], len(lex)))
    print()
    print("★ 如果最好的一组和默认（1.5 / 0.75）打平或只高 1 题 —— 那也是结论：")
    print("    BM25 的瓶颈不在调参，在【词面匹配本身】→ 支撑二期换向量检索")


if __name__ == "__main__":
    main()
