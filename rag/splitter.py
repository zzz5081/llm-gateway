"""文档切分：把一篇长文本切成若干块（chunk）。

为什么必须切分：
  · 整篇拿去检索 → 太粗（一段相关就给整篇打高分）
  · 整篇喂给模型 → 太贵，而且有上下文长度上限
"""


def split_text(text: str, max_chars: int = 500, overlap: int = 80) -> list[str]:
    """把长文本切成若干块。

    参数
      text       原始文本
      max_chars  每一块最多多少个字符（一期用「字符数」近似 token 数）
      overlap    相邻两块之间重叠多少个字符

    规则
      1. 每块长度都必须 <= max_chars
      2. 相邻块之间要有 overlap 个字符的重叠
         （否则一句话正好被切在中间，两半都读不懂）
      3. 空白字符（空格 / 换行）可以丢；
         **汉字和英文字母一个都不能丢**
      4. 空文本 / 纯空白 → 返回 []
      5. 【加分项，不是必须】先按空行（\\n\\n）分段落，短段落合并、超长段落再按长度切
         —— 这样切出来的块语义更完整，召回率更高

    ⚠️ 先看这三行，这是最容易错的地方：
      · 按长度切时，「每块往前推进多少」= max_chars - overlap，**不是 max_chars**
          写成 max_chars      → 块之间没有重叠（切在句中就丢了上下文）
          写成 max_chars+overlap → 每块之间丢 overlap 个字（直接丢内容）
      · 结束条件用 i < len(text)，不要用「块数够了就停」
      · overlap 必须小于 max_chars，否则每块推进距离 <= 0 → 死循环

    返回值：list[str]
    """
    text = text.strip()
    if overlap >= max_chars:
        raise ValueError("错误，死循环")
    if not text:
        return []
    res = []
    l = 0
    while l < len(text):
        res.append(text[l:l+max_chars])
        if l+max_chars >= len(text):
            break
        l += max_chars - overlap
    return res

    
