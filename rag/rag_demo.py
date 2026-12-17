# -*- coding: utf-8 -*-
"""RAG 最小可跑脚本：文档 → 切分 → 分词 → 检索 → 打印

它【不做】的事：
    ❌ 不调 LLM（那是第 3 步 generator.py 的活）
    ❌ 不存数据库（那是第 2 阶段 index.py 的活）

它只回答一个问题：**检索准不准。**
如果检索本身就找错块，后面接多强的模型都是白搭。

怎么跑（在 llm_gateway 目录下）：
    D:\\pythen\\python.exe rag\\rag_demo.py
    D:\\pythen\\python.exe rag\\rag_demo.py 某篇文章.txt

用法：不带参数就用下面这段内置示例文本；带参数就读那个文件（UTF-8）。
"""

import sys
from pathlib import Path

from splitter import split_text
from tokenizer import tokenize
from bm25 import BM25


# ───────────── 内置示例文本（277 字，讲的就是这个项目本身）─────────────

SAMPLE = """检索增强生成是一种把外部知识接入大模型的方法。
它先从文档库里找出与问题最相关的片段，再把这些片段拼进提示词交给模型生成答案。
第一个好处是知识可以随时更新，不用重新训练模型。

第二个好处是答案可以附上出处，用户能自己核对，减少瞎编。
第三个好处是成本更低，不需要把整篇文档都塞进上下文。

实践中最大的难点是切分：切得太碎会丢上下文，切得太大又检索不准。
切分时相邻块之间要留一点重叠，否则一句话正好被切在中间，两半都读不懂。

切分之后还要分词，因为中文没有空格，不切词就没法算相关性。
分词时要先去掉标点和空白，再切词，最后去掉没有区分度的停用词。

最后是打分：给每个候选块算一个相关度，按分数排前几名交给模型。
最常用的打分方法是 BM25，它同时考虑词频、词的稀缺性和块的长度。"""


# ───────────── 要问的问题 ─────────────

QUESTIONS = [
    "切分和分词有什么区别",
    "BM25 是怎么打分的",
    "为什么不用重新训练模型",
    "相邻块之间为什么要留重叠",
    "今天北京天气怎么样",        # ← 故意放一个文档里根本没有的问题
]


def load_text(file_arg):
    """不带参数用内置示例，带参数读文件。"""
    if not file_arg:
        return SAMPLE
    p = Path(file_arg)
    if not p.exists():
        print("[错误] 文件不存在：" + str(p))
        sys.exit(2)
    return p.read_text(encoding="utf-8")


def build_index(text, max_chars=200, overlap=40):
    """把原文变成「块的列表 + 每块的分词 + 建好的 BM25 索引」。

    返回 (chunks, docs, bm25)：
      chunks  list[str]        每块的原始文本（打印时要显示它）
      docs    list[list[str]]  每块分词后的词列表（喂给 BM25）
      bm25    BM25 实例

    ⚠️ 三者的下标必须一一对应：chunks[i] 和 docs[i] 是同一块
    """
    chunks = split_text(text,max_chars,overlap)
    docs = []
    for d in chunks:
        docs.append(tokenize(d))
    bm25 = BM25(docs)
    return (chunks,docs,bm25)
        



def ask(bm25, question, top_k=3):
    """对一个自然语言问题做检索。

    返回 [(块号, 分数), ...]，按分数从高到低。

    ⚠️ 问题也要先过 tokenize —— 检索是「词 vs 词」，
       直接拿原始句子去比，永远匹配不上
    """
    q = tokenize(question)
    res = bm25.search(q,top_k)
    return res


def main():
    file_arg = sys.argv[1] if len(sys.argv) > 1 else None
    text = load_text(file_arg)

    chunks, docs, bm25 = build_index(text,max_chars=100, overlap=20)

    print("=" * 68)
    print("原文 " + str(len(text)) + " 字  →  切成 " + str(len(chunks)) + " 块")
    print("每块词数：" + str([len(d) for d in docs]))
    print("=" * 68)

    hit_count = 0
    for qi, q in enumerate(QUESTIONS, 1):
        hits = ask(bm25, q, top_k=3)
        print("")
        print("[问题 " + str(qi) + "] " + q)
        if not hits:
            print("    （没有命中任何块 —— 文档库里没有相关内容）")
            continue
        hit_count += 1
        for idx, score in hits:
            preview = chunks[idx].replace("\n", " ").replace("  ", " ").strip()
            if len(preview) > 42:
                preview = preview[:42] + "…"
            print("    " + format(score, "7.4f") + "   块" + str(idx) + "  " + preview)

    print("")
    print("=" * 68)
    print("共 " + str(len(QUESTIONS)) + " 个问题：" + str(hit_count) + " 个有命中，"
          + str(len(QUESTIONS) - hit_count) + " 个无命中")
    print("★ 最后那个「今天北京天气怎么样」文档里本来就没有 → 无命中才是对的")
    print("=" * 68)


if __name__ == "__main__":
    main()
