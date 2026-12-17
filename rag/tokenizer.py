"""中文分词：把一段文本切成「检索用的词」。

为什么必须有这一步：
  中文没有空格。不切词，BM25 拿整句去和文档比，几乎永远匹配不上。
  英文反过来 —— 单词天然有空格，所以英文检索不需要这一步。

用 jieba（纯 Python，无编译依赖，18MB）：
    import jieba
    jieba.lcut("检索增强生成")   →  ['检索', '增强', '生成']
"""

import jieba


# 停用词：在检索里几乎没有区分度的词。
# 一个词出现在所有文档里 → 它区分不了文档 → 只会给所有块加同样的分（白算）
STOPWORDS = set("""
的 了 是 在 我 有 和 就 不 人 都 一 上 也 很 到 说 要 去 你 会 着 没有 看 好 自己 这
之 与 及 或 等 被 把 从 对 为 以 而 但 并 其 该 此 那 个 们 他 她 它 我们 你们 他们
一个 一些 什么 怎么 如何 可以 能够 需要 应该 进行 通过 由于 因为 所以 但是 如果 虽然
""".split())

# 标点符号（中英文都算）
# ⚠️ 注意这里既有全角也有半角 —— 只写半角会漏掉中文文章里的一大半标点
PUNCT = set("，。！？、；：「」『』（）《》〈〉【】〔〕…—～·"
            ",.!?;:\"'()[]{}<>/\\|@#$%^&*_+=~`^")


def tokenize(text: str) -> list[str]:

    # ── 1. 空判断（strip 要接住）
    t = text.strip()                  # ← 把返回值赋给 t
    if not t:
        return []

    # ── 2. 统一小写
    t = t.lower()

    # ── 3. 按【字符】只去掉标点和空白（这一步不碰停用词）
    kept = []
    for ch in t:
        if ch in PUNCT or ch.isspace():
            continue
        kept.append(ch)
    if not kept:
        return []

    # ── 4. 切词
    words = jieba.lcut("".join(kept))

    # ── 5. 按【词】去停用词 —— 新建 out，不在 words 上删
    out = []
    for w in words:
        if not w:
            continue
        if w in STOPWORDS:
            continue
        out.append(w)

    return out
