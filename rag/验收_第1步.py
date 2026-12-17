# -*- coding: utf-8 -*-
"""RAG 第 1 步验收：文档切分 + 中文分词

怎么跑（在 llm_gateway 目录下）：
    cd C:\\Users\\zzz\\Desktop\\code-practice\\llm_gateway
    D:\\pythen\\python.exe rag\\验收_第1步.py

它做什么：
    调你的 split_text() / tokenize()，跑 18 项检查，每项都打印实测值。
    全绿才算过；红的那一行下面会写「实际返回什么」。
"""

import os
import sys

# 让中文在 PowerShell 里正常显示（否则会变成一堆问号）
try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
IMPL = os.environ.get("RAG_IMPL") or HERE
sys.path.insert(0, IMPL)

FAILS = []
CHECKS = [0]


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
    """fn() 返回 (cond, detail)；异常也算不通过，但不会打断整个脚本。"""
    try:
        cond, detail = fn()
    except NotImplementedError:
        cond, detail = False, "还是 NotImplementedError —— 先写实现再跑"
    except Exception as e:
        cond, detail = False, "抛异常 " + type(e).__name__ + ": " + str(e)
    ok(name, cond, detail)


def section(title):
    print("")
    print("=" * 68)
    print(title)
    print("=" * 68)


# ─────────────────────────── 测试数据 ───────────────────────────

PARAS = [
    "检索增强生成是一种把外部知识接入大模型的方法。",
    "它先从文档库里找出与问题最相关的片段，再把这些片段拼进提示词交给模型生成答案。",
    "第一个好处是知识可以随时更新，不用重新训练模型。",
    "第二个好处是答案可以附上出处，用户能自己核对，减少瞎编。",
    "第三个好处是成本更低，不需要把整篇文档都塞进上下文。",
    "实践中最大的难点是切分：切得太碎会丢上下文，切得太大又检索不准。",
]
# 带段落结构的长文本（空行分隔），每段带唯一编号防止定位歧义
TEXT_PARA = "\n\n".join("第" + str(i + 1) + "段：" + PARAS[i % 6] for i in range(12))

# 一整段没有换行的超长文本 —— 只能按长度切
TEXT_ONE = "".join(
    "第" + str(i) + "条：检索增强生成把外部知识接入大模型。" for i in range(40)
)

SHORT = "检索增强生成是一种把外部知识接入大模型的方法。"


def spans_of(text, chunks):
    """贪心地把每个块定位回原文，返回 [(start, end), ...]；定位失败返回 (None, 那块)"""
    spans = []
    cursor = 0
    for c in chunks:
        p = text.find(c, cursor)
        if p < 0:
            p = text.find(c)
        if p < 0:
            return None, c
        spans.append((p, p + len(c)))
        cursor = p
    return spans, None


# ─────────────────────────── 一、切分 ───────────────────────────

from splitter import split_text

section("一、切分 split_text()")

guard(
    "S1  空字符串 → []",
    lambda: (split_text("") == [], "实际返回 " + repr(split_text(""))),
)

guard(
    "S2  纯空白 → []",
    lambda: (
        split_text("   \n\n \t  ") == [],
        "实际返回 " + repr(split_text("   \n\n \t  ")),
    ),
)


def _s3():
    r = split_text(SHORT, max_chars=500, overlap=80)
    if len(r) != 1:
        return False, "原文才 " + str(len(SHORT)) + " 字，却切出了 " + str(len(r)) + " 块"
    if r[0].strip() != SHORT:
        return False, "内容被改了：实际 " + repr(r[0]) + "，期望 " + repr(SHORT)
    return True, ""


guard("S3  短文本 → 恰好 1 块，且内容 == 原文", _s3)

MAXC, OV = 100, 20


def _split_para():
    return split_text(TEXT_PARA, max_chars=MAXC, overlap=OV)


def _s4a():
    r = _split_para()
    return len(r) > 1, "原文 " + str(len(TEXT_PARA)) + " 字，只切出 " + str(len(r)) + " 块"


def _s4b():
    r = _split_para()
    if not r:
        return False, "返回空列表"
    worst = max(len(c) for c in r)
    return worst <= MAXC, "最长块 " + str(worst) + " 字 > max_chars=" + str(MAXC)


def _s4c():
    r = _split_para()
    return (
        isinstance(r, list) and all(isinstance(c, str) and c.strip() for c in r),
        "必须是 list[str] 且每块 strip 后非空；实际" + repr(r[:3]),
    )


guard("S4a 长文本 → 切成多块", _s4a)
guard("S4b 每块长度都 <= max_chars", _s4b)
guard("S4c 返回 list[str]，没有空块", _s4c)


def _s5a():
    r = _split_para()
    t = TEXT_PARA.strip()
    spans, bad = spans_of(t, r)
    if spans is None:
        return False, "这一块不是原文的连续子串（被你改写/拼接了）：" + repr(bad[:40])
    return True, ""


def _s5b():
    r = _split_para()
    t = TEXT_PARA.strip()
    spans, bad = spans_of(t, r)
    if spans is None:
        return False, "无法定位，先修好 S5a"
    covered = [False] * len(t)
    for a, b in spans:
        for k in range(max(0, a), min(len(t), b)):
            covered[k] = True
    lost = [t[i] for i in range(len(t)) if not covered[i] and not t[i].isspace()]
    return not lost, (
        "丢了 " + str(len(lost)) + " 个非空白字符，例如 "
        + repr("".join(lost[:30]))
        + "  ← 这是「每块推进 max_chars+overlap」的典型症状"
    )


guard("S5a 每块都是原文的连续子串（没改写）", _s5a)
guard("S5b 没有丢字（汉字/字母全覆盖）", _s5b)


def _s6():
    r = split_text(TEXT_ONE, max_chars=MAXC, overlap=OV)
    t = TEXT_ONE.strip()
    spans, bad = spans_of(t, r)
    if spans is None:
        return False, "定位失败：" + repr((bad or "")[:40])
    if len(spans) < 2:
        return False, "一整段 " + str(len(TEXT_ONE)) + " 字只切出 1 块，没按长度切"
    spans = sorted(spans)
    gaps = [a[1] - b[0] for a, b in zip(spans, spans[1:])]
    bad_i = [g for g in gaps if g <= 0]
    return not bad_i, (
        "相邻块重叠量 = " + str(gaps[:8])
        + "（正数=重叠，0 或负数=没接上）。写成 i += max_chars 就会全 0"
    )


guard("S6  超长单段切开后，相邻块之间有 overlap", _s6)


def _s7():
    r = split_text(TEXT_ONE, max_chars=MAXC, overlap=OV)
    n = len(r)
    upper = len(TEXT_ONE) // (MAXC - OV) + 3
    return n <= upper, str(n) + " 块，理论上限 " + str(upper) + " 块 —— 太多了，可能死循环式推进"


guard("S7  块数合理（没有原地打转）", _s7)


def _s8():
    r = split_text(TEXT_ONE, max_chars=MAXC, overlap=OV)
    bad = [c for c in r if "\ufffd" in c]
    return not bad, "有块含乱码替换字符 U+FFFD（说明按字节切了）"


guard("S8  没有把中文切坏（无 U+FFFD）", _s8)


def _s9():
    r = _split_para()
    t = TEXT_PARA.strip()
    spans, bad = spans_of(t, r)
    if spans is None:
        return False, "定位失败，先修 S5a"
    starts = [a for a, b in spans]
    return starts == sorted(starts), "块的起点不是递增的，顺序乱了：" + str(starts)


guard("S9  块的顺序 == 原文顺序", _s9)


def _s10():
    r = split_text(TEXT_ONE, max_chars=MAXC, overlap=OV)
    if len(r) < 2:
        return False, "只切出 " + str(len(r)) + " 块"
    dup = [i for i in range(1, len(r)) if r[i] == r[i - 1]]
    return not dup, (
        "第 " + str(dup[:6]) + " 块和它上一块【内容完全相同】（共 "
        + str(len(dup)) + " 处）—— 同一段被追加了两次"
    )


guard("S10 相邻块不完全相同（没有重复追加）", _s10)

# 161 个互不相同的汉字：正好制造「最后一块整块都落在重叠区里」的边界
TEXT_TAIL = "".join(chr(0x4E00 + i) for i in range(161))


def _s11():
    r = split_text(TEXT_TAIL, max_chars=MAXC, overlap=OV)
    if len(r) < 2:
        return False, "只切出 " + str(len(r)) + " 块"
    ends = []
    pos = 0
    for c in r:
        p = TEXT_TAIL.find(c, pos)
        if p < 0:
            return False, "定位失败，先修 S5a"
        ends.append((p, p + len(c)))
        pos = p
    tail = [b for a, b in ends]
    bad = [(i, tail[i - 1], tail[i]) for i in range(1, len(tail)) if tail[i] <= tail[i - 1]]
    return not bad, (
        "第 " + str(bad[:3]) + " 处（块号, 上一块右端, 本块右端）—— "
        "本块没有带来任何新内容，整块都落在上一块的重叠区里；"
        "块数 " + str(len(r)) + "，最后一块只有 " + str(len(r[-1])) + " 字"
    )


guard("S11 每块都带来新内容（块右端严格递增）", _s11)


# ─────────────────────────── 二、分词 ───────────────────────────

from tokenizer import tokenize

section("二、分词 tokenize()")

guard("T1  空字符串 → []", lambda: (tokenize("") == [], "实际 " + repr(tokenize(""))))
guard(
    "T2  纯空白 → []",
    lambda: (tokenize("   \n\t  ") == [], "实际 " + repr(tokenize("   \n\t  "))),
)
guard(
    "T3  纯标点 → []",
    lambda: (
        tokenize("，。！？；：「」（）") == [],
        "实际 " + repr(tokenize("，。！？；：「」（）")),
    ),
)


def _t4():
    toks = tokenize("这是一种把外部知识接入大模型的方法")
    bad = [w for w in ("的", "是", "这") if w in toks]
    return not bad, "停用词没去掉：" + repr(bad) + "，实际 " + repr(toks)


def _t4b():
    src = "由于如果虽然什么怎么如何需要能够应该进行"
    toks = tokenize(src)
    return toks == [], (
        "这串全是【多字停用词】，应全部去掉（期望 []），实际 " + repr(toks)
    )


def _t5():
    toks = tokenize("RAG 和 BM25 与 Python 都支持")
    missing = [w for w in ("rag", "bm25", "python") if w not in toks]
    return not missing, "期望小写后含 ['rag','bm25','python']，缺 " + repr(missing) + "，实际 " + repr(toks)


def _t6():
    toks = tokenize("文档编号第 123 条")
    return "123" in toks, "数字应保留，实际 " + repr(toks)


def _t7():
    toks = tokenize("检索增强生成是一种结合检索与生成的技术")
    return len(toks) >= 4, "中文长句应切出 >= 4 个词，实际 " + repr(toks)


def _t8():
    toks = tokenize("检索，增强。\n生成！\t切分：难点（大小）  三个空格")
    ws = [t for t in toks if not t.strip()]
    if ws:
        return False, "输出里有纯空白 token：" + repr(ws[:6])
    bad = [t for t in toks if len(t) != len(t.strip())]
    return not bad, "这些词带首尾空白：" + repr(bad[:6]) + "，实际 " + repr(toks)


def _t9():
    toks = tokenize("检索，增强。生成！切分")
    bad = [t for t in toks if any(ch in "，。！？" for ch in t)]
    return not bad, "标点粘在词上了：" + repr(bad)


def _t10():
    toks = tokenize("RAG 是什么？RAG 就是检索增强生成")
    return toks.count("rag") == 2, "同一个词出现两次应返回两次，实际 " + repr(toks)


guard("T4  停用词被去掉（的/是/这）", _t4)
guard("T4b 多字停用词也去掉（由于/如果/需要…）", _t4b)
guard("T5  英文统一小写（RAG→rag）", _t5)
guard("T6  数字保留", _t6)
guard("T7  中文能切成多个词（不是整句一个）", _t7)
guard("T8  每个词都不带首尾空白、非空", _t8)
guard("T9  标点不粘在词上", _t9)
guard("T10 重复的词返回重复次数（不做 set 去重）", _t10)


# ─────────────────────────── 汇总 ───────────────────────────

section("汇总")

TOTAL = CHECKS[0]
passed = TOTAL - len(FAILS)
print("  通过 " + str(passed) + " / " + str(TOTAL))
if FAILS:
    print("")
    print("  没过的是：")
    for f in FAILS:
        print("    · " + f)
    print("")
    print("  ⚠️ 只有【全部 PASS】才算第 1 步完成。")
    sys.exit(1)
else:
    print("")
    print("  ✅ 全绿。第 1 步完成 —— 把输出贴给 AI，然后把这块代码 commit 掉。")
    sys.exit(0)
