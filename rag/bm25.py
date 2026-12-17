"""BM25 打分：给「一个问题 vs 一个候选块」算相关性分数。

━━━ 为什么不是「数匹配到几个词」就够了 ━━━

  最朴素的做法：query 里的词，在块里出现几次就加几分。
  三个地方会翻车：

  ① 长块天然词多 → 长块永远赢
       一个 500 字的块，"检索"出现 3 次；一个 50 字的块只出现 1 次。
       但那个 50 字的块可能整块就在讲检索。
       → 需要【长度归一化】：块越长，同样的词频越不值钱

  ② 常见词到处都是 → 匹配上没有区分度
       "的"、"是"、"一个" 在每一块里都有。匹配到它们等于没匹配。
       → 需要【IDF · 逆文档频率】：一个词出现的块越多，它越不值钱

  ③ 词频翻倍不等于重要性翻倍
       一个词在块里出现 10 次，不代表它比出现 1 次重要 10 倍。
       出现第 2 次还算有信息，出现第 10 次基本是重复啰嗦。
       → 需要【TF 饱和】：分数随词频增长，但增长越来越慢，有上限

  BM25 = IDF（稀缺性） × TF 饱和（词频） × 长度归一化（公平）


━━━ 公式 ━━━

  score(query, d) = Σ_{t ∈ query}  IDF(t) ·  [ f(t,d) · (k1 + 1) ]
                                            ─────────────────────────────────────
                                            [ f(t,d) + k1 · (1 - b + b·|d|/avgdl) ]
                                              ╰──────── tf_part ────────╯

  其中：
    f(t,d)  = 词 t 在块 d 里出现的次数（term frequency，TF）
    |d|     = 块 d 的词数
    avgdl   = 所有块的平均词数
    k1      = TF 饱和参数，通常 1.2 ~ 2.0（越大越不容易饱和）
    b       = 长度归一化强度，通常 0.75（0 = 不归一化，1 = 完全归一化）

  IDF(t) = ln( 1 + (N - n(t) + 0.5) / (n(t) + 0.5) )
    N     = 总块数
    n(t)  = 含有词 t 的块数
    ⚠️ 外面的 ln(... + 1) 和分子分母各 +0.5 都是【平滑】：
       防 n(t) = 0 时除零，也防 IDF 变成负数


━━━ 三个量该怎么理解（先想清这个，写代码才不瞎） ━━━

  IDF：一个词越少见越值钱
        N=4 时：
          n=1（只在 1 个块里出现）→ IDF = ln(1 + 3.5/1.5) = 1.204
          n=2                      → IDF = ln(1 + 2.5/2.5) = 0.693
          n=3                      → IDF = ln(1 + 1.5/3.5) = 0.357
          n=4（每块都有）            → IDF = ln(1 + 0.5/4.5) = 0.105
        ★ 同一段文本里，「只在 1 个块出现的词」比「每块都有的词」值 11.5 倍

  TF 饱和：出现次数越多，加分越慢
        k1=1.5、长度归一化关掉（norm=1）时：
          f=1 → 2.5/2.5 = 1.000
          f=2 → 5.0/3.5 = 1.429
          f=3 → 7.5/4.5 = 1.667
          f=10 → 25/11.5 = 2.174
          f=∞ → 上限就是 k1+1 = 2.5
        ★ f 从 1 涨到 10（10 倍），分数只涨 2.2 倍 —— 这就是饱和

  长度归一化：块越长，同样的词频越打折扣
        b=0.75 时，norm = 1 - b + b · |d|/avgdl
          |d| = avgdl      → norm = 1.000（不奖不罚）
          |d| = 2 × avgdl  → norm = 1.750（分母变大，分数变小）
          |d| = 0.5× avgdl → norm = 0.625（分母变小，分数变大）
        ★ b=0 就是彻底关掉长度归一化
"""

import math
from collections import Counter


class BM25:
    """先建索引（一次），再反复查询（很多次）。

    把索引建在 __init__ 里，是因为分块和词频在一轮问答里不会变，
    每次 query 都重算一遍是浪费。
    """

    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75):
        """docs 是【已经分好词的块列表】，不是原始文本。

        参数
          docs  list[list[str]]，例如 [["检索","增强","生成"], ["向量","检索"]]
                ⚠️ 传原始文本进来是错的 —— 那是 tokenizer 的活
          k1    TF 饱和参数，默认 1.5
          b     长度归一化强度，默认 0.75

        这个方法里要算好并存下来（后面 score() 要用）：
          self.docs   = 原样的 docs（不要改它）
          self.k1 / self.b
          self.N      = 块数
          self.avgdl  = 所有块的平均词数 = 总词数 / 块数
                        ⚠️ 总词数为 0 时（所有块都空）avgdl 会是 0，
                          后面 |d|/avgdl 会除零 → 要么这里兜住，要么 score() 里兜住
          self.tf     = 每个块自己的词频，建议每个块一个 collections.Counter
          self.df     = 每个词出现在【多少个块】里（不是总次数！）
                        ⚠️ 这是最容易错的一个：df 数的是"块数"，不是"次数"
                           一个词在同一块里出现 5 次，df 只 +1
        """
        self.docs = docs
        self.k1 = k1
        self.b = b
        self.N = len(docs)
        total = 0
        for count in self.docs:
            total += len(count)
        if len(self.docs) == 0:
          self.avgdl = 0
        else:
          self.avgdl = total/len(self.docs)
        self.tf = {}
        for d in range(len(self.docs)):
            self.tf[d] = Counter(self.docs[d])
        self.df = {}
        for d in self.docs:
            s = set(d)
            for i in s:
                if i in self.df:
                    self.df[i] += 1
                else:
                    self.df[i] = 1
            
                

    def idf(self, term: str) -> float:
        """IDF(term) = ln(1 + (N - n + 0.5) / (n + 0.5))

        n = self.df.get(term, 0)
        ⚠️ term 从没出现过时 n=0，公式仍然成立（ln(1 + (N+0.5)/0.5)），不用特殊处理
        """
        res = math.log(1 + (self.N - self.df.get(term,0) + 0.5) / (self.df.get(term,0) + 0.5))
        return res

    def score(self, query: list[str], i: int) -> float:
        """第 i 个块对 query 的 BM25 分数。

        对 query 里每个词 t：
          ① 算 f = 这个词在第 i 块里出现的次数（用 self.tf[i]）
          ② 算 norm = 1 - b + b * (len(self.docs[i]) / self.avgdl)
          ③ tf_part = f * (k1 + 1) / (f + k1 * norm)
          ④ 累加 idf(t) * tf_part

        ⚠️ 三个容易错的地方：
          · f = 0 时别做除法 —— tf_part 直接就是 0，跳过即可
          · avgdl = 0（全空）时要兜住，别除零
          · query 里的词重复出现时怎么算，是你自己的选择（算两次 / 去重算一次都行），
            只要在文档里写清楚
        """
        res = 0
        for t in query:
          f = self.tf[i][t]
          if self.avgdl == 0 or f == 0:
              continue
          norm = 1 - self.b + self.b*(len(self.docs[i])/self.avgdl)
          tf_part = f*(self.k1 + 1) / (f+self.k1*norm)
          res += self.idf(t) * tf_part
        return res
    # 重复词算两次

    def search(self, query: list[str], top_k: int = 3, min_score=None) -> list[tuple[int, float]]:
        """返回 [(块号, 分数), ...]，按分数【从高到低】，最多 top_k 个。

        ⚠️ 分数为 0 的块该怎么办，也是你自己的选择；
           但 top_k 大于块数时不能报错，要返回全部。
        """
        dic = {}
        for i in range(len(self.docs)):
            score = self.score(query,i)
            if score <= 0:
                continue
            if min_score is not None and score < min_score:
                continue
            dic[i] = score
        dic_sorted = dict(sorted(dic.items(),key=lambda x: x[1],reverse=True))
        res = []
        for k,k_score in dic_sorted.items():
            if len(res) >= top_k:
                break
            res.append((k,k_score))
        return res            