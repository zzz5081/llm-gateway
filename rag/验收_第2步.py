# -*- coding: utf-8 -*-
"""RAG 第 2 步验收：BM25 打分

怎么跑（在 llm_gateway 目录下）：
    cd C:\\Users\\zzz\\Desktop\\code-practice\\llm_gateway
    D:\\pythen\\python.exe rag\\验收_第2步.py

它做的不是「对答案」，而是验 18 条【性质】。
BM25 的实现细节可以有自己的写法，但只要这 18 条性质都成立，检索就是对的。
"""

import os
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

HERE = os.path.dirname(os.path.abspath(__file__))
IMPL = os.environ.get("RAG_IMPL") or HERE
sys.path.insert(0, IMPL)

from bm25 import BM25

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
    try:
        cond, detail = fn()
    except NotImplementedError:
        cond, detail = False, "还是 NotImplementedError —— 先写实现再跑"
    except Exception as e:
        cond, detail = False, "抛异常 " + type(e).__name__ + ": " + str(e)
    ok(name, cond, detail)


def close(a, b, tol=1e-6):
    try:
        return abs(float(a) - float(b)) <= tol * max(1.0, abs(float(b)))
    except Exception:
        return False


def section(t):
    print("")
    print("=" * 68)
    print(t)
    print("=" * 68)


# ───────────────────── 测试数据 ─────────────────────
# 4 个块，长度【全部相等】= 3
#   → 长度归一化对它们不起作用（norm 恒为 1）
#   → 这样 B5~B8 测的就是纯粹的 IDF 和 TF
D = [
    ["检索", "甲", "乙"],          # 0   检索 f=1
    ["检索", "检索", "乙"],        # 1   检索 f=2
    ["检索", "检索", "检索"],      # 2   检索 f=3
    ["独特", "甲", "丙"],          # 3   独特/丙 只在这个块里出现
]
# 实测的词分布（N=4）：
#   检索  df=3   甲 df=2   乙 df=2   丙 df=1   独特 df=1
#   IDF: 检索 0.3567 / 甲 0.6931 / 乙 0.6931 / 丙 1.2040 / 独特 1.2040

# 长度不等的一对，专测长度归一化
DL = [
    ["检索", "甲"],                              # 0   |d|=2
    ["检索", "甲", "乙", "丙", "丁", "戊"],       # 1   |d|=6
]                                                # avgdl=4

Q = ["检索"]
QB = ["检索", "甲"]     # 这个 query 让 4 个块都得分 > 0

section("一、建索引（__init__）")


def _b1():
    m = BM25(D)
    return m.N == 4, "N 应为 4，实际 " + str(getattr(m, "N", "没有 N 属性"))


def _b2():
    m = BM25(D)
    return close(m.avgdl, 3.0), "avgdl 应为 3.0（12 个词 / 4 块），实际 " + str(getattr(m, "avgdl", "没有"))


def _b3():
    m = BM25(D)
    snap = [list(x) for x in D]
    BM25(D).search(QB, top_k=4)
    unchanged = [list(x) for x in D] == snap
    return unchanged, "search() 之后输入 docs 被改了 —— 你不该动调用方传进来的列表"


guard("B1  N == 4", _b1)
guard("B2  avgdl == 3.0", _b2)
guard("B3  不修改传入的 docs", _b3)


section("二、IDF（稀缺性）")


def _b4():
    m = BM25(D)
    return close(m.idf("检索"), 0.35667, 1e-3), "idf(检索) 期望 ≈ 0.35667（df=3, N=4），实际 " + str(
        m.idf("检索")
    )


def _b5():
    m = BM25(D)
    return close(m.idf("独特"), 1.20397, 1e-3), "idf(独特) 期望 ≈ 1.20397（df=1, N=4），实际 " + str(
        m.idf("独特")
    )


def _b6():
    m = BM25(D)
    a = m.idf("独特")     # df=1
    b = m.idf("甲")       # df=2
    c = m.idf("检索")     # df=3
    return (a > b > c), (
        "词越少见 IDF 越大：df=1 → " + format(a, ".4f") + " / df=2 → "
        + format(b, ".4f") + " / df=3 → " + format(c, ".4f")
    )


def _b7():
    m = BM25(D)
    return close(m.idf("从来没有这个词"), 2.302585, 1e-3), (
        "没出现过的词 df=0，公式仍应成立：idf = ln(1 + (4+0.5)/0.5) = ln(10) ≈ 2.30259，实际 "
        + str(m.idf("从来没有这个词"))
    )


guard("B4  idf(检索) ≈ 0.35667（df=3）", _b4)
guard("B5  idf(独特) ≈ 1.20397（df=1）", _b5)
guard("B6  df 越小 IDF 越大", _b6)
guard("B7  df=0 时公式不炸、仍成立", _b7)


section("三、TF（词频 + 饱和）")


def _b8():
    m = BM25(D)
    s1, s2, s3 = m.score(Q, 0), m.score(Q, 1), m.score(Q, 2)
    return (s1 < s2 < s3), (
        "f=1 → " + format(s1, ".4f") + " / f=2 → " + format(s2, ".4f")
        + " / f=3 → " + format(s3, ".4f") + "，应严格递增"
    )


def _b9():
    m = BM25(D)
    s1, s3 = m.score(Q, 0), m.score(Q, 2)
    if s1 <= 0:
        return False, "f=1 的分数居然是 " + str(s1) + "，先修 B8"
    ratio = s3 / s1
    return ratio < 2.5, (
        "f 从 1 涨到 3（3 倍），分数只涨了 " + format(ratio, ".3f")
        + " 倍 —— 这是饱和。如果接近 3.0 说明没做饱和（tf_part 退化成 f）"
    )


def _b10():
    m = BM25(D)
    s3 = m.score(Q, 2)
    return s3 > 0, "f=3 的块分数应该 > 0，实际 " + str(s3)


guard("B8  词频越多分越高（严格递增）", _b8)
guard("B9  词频有饱和（3 倍词频涨不到 3 倍分）", _b9)
guard("B10 f>0 时分数为正", _b10)


section("四、长度归一化（长块吃亏）")


def _b11():
    m = BM25(DL)
    short, long_ = m.score(Q, 0), m.score(Q, 1)
    return (short > long_), (
        "同样 f=1：|d|=2 的块 " + format(short, ".4f")
        + " / |d|=6 的块 " + format(long_, ".4f") + "，短块应该更高（长块被惩罚）"
    )


def _b12():
    m = BM25(DL, b=0.0)
    a, b = m.score(Q, 0), m.score(Q, 1)
    return close(a, b, 1e-9), (
        "b=0 应该彻底关掉长度归一化，两块的分数应相等："
        + format(a, ".6f") + " vs " + format(b, ".6f")
    )


def _b13():
    lo = BM25(D, k1=1.5)
    hi = BM25(D, k1=3.0)
    r_lo = lo.score(Q, 2) / lo.score(Q, 0)
    r_hi = hi.score(Q, 2) / hi.score(Q, 0)
    return (r_hi > r_lo), (
        "k1 越大饱和越晚 → 高频词优势越大。k1=1.5 时比值 " + format(r_lo, ".4f")
        + "，k1=3.0 时比值 " + format(r_hi, ".4f") + "，应增大"
    )


guard("B11 b>0 时短块分数更高", _b11)
guard("B12 b=0 时长度归一化关闭", _b12)
guard("B13 k1 变大 → 高频优势变大", _b13)


section("五、检索 search()")


def _b14():
    m = BM25(D)
    r = m.search(QB, top_k=4)
    if not isinstance(r, list):
        return False, "应返回 list，实际返回 " + type(r).__name__
    if len(r) < 2:
        return False, "query " + repr(QB) + " 应该让 4 个块都有分，实际只返回 " + str(len(r)) + " 条"
    scores = [x[1] for x in r]
    return scores == sorted(scores, reverse=True), "返回的分数不是从高到低：" + repr(scores)


def _b15():
    m = BM25(D)
    r = m.search(QB, top_k=2)
    return len(r) <= 2, "top_k=2 却返回了 " + str(len(r)) + " 条"


def _b16():
    m = BM25(D)
    try:
        r = m.search(QB, top_k=99)
    except Exception as e:
        return False, "top_k 大于块数时不该报错，实际抛 " + type(e).__name__ + ": " + str(e)
    return len(r) <= 4, "总共只有 4 块，却返回了 " + str(len(r)) + " 条"


def _b17():
    m = BM25(D)
    top = m.search(QB, top_k=1)
    best = max(m.score(QB, i) for i in range(4))
    if not top:
        return False, "search 返回空"
    return close(top[0][1], best, 1e-9), (
        "search 第一名 " + format(top[0][1], ".6f")
        + " 应该等于所有块里的最高分 " + format(best, ".6f")
    )


guard("B14 search 结果按分数降序", _b14)
guard("B15 top_k 生效（截断）", _b15)
guard("B16 top_k > 块数时不报错", _b16)
guard("B17 search 第一名 == 所有块的最高分", _b17)


section("六、边界")


def _b18():
    m = BM25([[], []])
    try:
        r = m.search(Q, top_k=3)
    except ZeroDivisionError:
        return False, "全空块时 avgdl = 0 → 除零了，要在 __init__ 或 score() 里兜住"
    except Exception as e:
        return False, "全空块时不该崩，实际抛 " + type(e).__name__ + ": " + str(e)
    if not isinstance(r, list):
        return False, "应返回 list，实际 " + type(r).__name__
    return True, ""


def _b19():
    m = BM25([["检索"]])
    r = m.search(["检索"], top_k=3)
    return len(r) == 1 and r[0][1] > 0, "只有 1 块时应该返回 1 条正分，实际 " + repr(r)


def _b20():
    m = BM25(D)
    return m.score([], 0) == 0.0, "空 query 应该得 0 分，实际 " + str(m.score([], 0))


def _b21():
    m = BM25(D)
    return m.score(["完全不存在的词"], 0) == 0.0, (
        "query 里的词从没出现过，应该得 0 分，实际 " + str(m.score(["完全不存在的词"], 0))
    )


guard("B18 全空块不除零、不崩", _b18)
guard("B19 只有 1 块也能查", _b19)
guard("B20 空 query → 0 分", _b20)
guard("B21 词完全不存在 → 0 分", _b21)


def _b22():
    try:
        m = BM25([])
        r = m.search(Q, top_k=3)
    except ZeroDivisionError:
        return False, (
            "BM25([]) 除零了 —— 用户一篇文档都没上传时就是【零个块】这个状态，必须能扛住。"
            "avgdl = 总词数 / 块数，块数为 0 时不能直接除"
        )
    except Exception as e:
        return False, "BM25([]) 不该崩，实际抛 " + type(e).__name__ + ": " + str(e)
    return isinstance(r, list), "应返回 list，实际 " + type(r).__name__


def _b23():
    m = BM25(D)
    # doc3 = ["独特","甲","丙"] —— 有「甲」，没有「检索」
    only_hit = m.score(["甲"], 3)
    mixed = m.score(["检索", "甲"], 3)
    if only_hit <= 0:
        return False, "score(['甲'], 3) 居然是 " + str(only_hit) + "，先修 B6 / B10"
    return close(mixed, only_hit, 1e-9), (
        "doc3 里没有「检索」但有「甲」。只查 ['甲'] 得 " + format(only_hit, ".4f")
        + "，查 ['检索','甲'] 得 " + format(mixed, ".4f")
        + " —— 两者应该【相等】。"
        + "查不到某个词时要【跳过这个词】，不能把整个分数清成 0"
    )


guard("B22 一篇文档都没有（BM25([])）不崩", _b22)
guard("B23 query 里某个词在块中不存在时，其余词照常计分", _b23)


def _b24():
    m = BM25(D)
    # 「检索」只出现在块 0 / 1 / 2；块 3 里没有
    r = m.search(["检索"], top_k=4)
    idx = [i for i, _ in r]
    return 3 not in idx, (
        "块 3 = " + repr(D[3]) + " 里没有「检索」，分数是 0，不该进检索结果。"
        "实际返回块号：" + repr(idx) + "（RAG 里把 0 分块当引用来源 = 纯噪声）"
    )


def _b25():
    m = BM25(D)
    base = m.search(["检索"], top_k=4)
    if len(base) < 2:
        return False, "先修 B24（默认应只返回正分块），当前只返回 " + str(len(base)) + " 条"
    if len(base) < 3:
        return False, "测试数据里应该有 3 个正分块，实际 " + str(len(base)) + " 条"
    second_idx, second_score = base[1]
    strict = m.search(["检索"], top_k=4, min_score=second_score)
    ids = [i for i, _ in strict]
    if len(strict) >= len(base):
        return False, (
            "min_score=" + format(second_score, ".4f") + " 没有过滤掉任何东西（还是 "
            + str(len(strict)) + " 条）—— search() 没接 min_score"
        )
    if second_idx not in ids:
        return False, (
            "min_score 是【含边界】的：分数正好等于 min_score 的块 " + str(second_idx)
            + " 必须还在结果里，实际只剩 " + repr(ids)
            + "。用 score > min_score 会把它错杀"
        )
    bad = [s for _, s in strict if s < second_score - 1e-9]
    return not bad, (
        "min_score=" + format(second_score, ".4f") + " 时不该出现更低的分数，实际 "
        + repr([round(s, 4) for _, s in strict])
    )


guard("B24 默认不返回 0 分块（0 分 = 一个查询词都没命中）", _b24)
guard("B25 min_score 生效，且【含】边界", _b25)


def _b26():
    m = BM25(D)
    r = m.search(["检索"], top_k=4, min_score=0.0)
    idx = [i for i, _ in r]
    return 3 not in idx, (
        "显式传 min_score=0.0 时，块 3（分数正好 0）仍然不该返回 —— "
        "「0 分 = 没命中」和「min_score 阈值」是两条【独立的】规则，"
        "用 if/elif 串起来就会变成「只有一条生效」。实际返回：" + repr(idx)
    )


guard("B26 显式传 min_score=0.0 时也不返回 0 分块", _b26)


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
    print("  ⚠️ 全部 PASS 才算第 2 步完成。")
    sys.exit(1)
else:
    print("")
    print("  ✅ 全绿。BM25 实现了 —— 贴给我 review，然后 commit。")
    sys.exit(0)
