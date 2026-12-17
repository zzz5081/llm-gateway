"""RAG 业务线：挂在 llm_gateway 上的一条新业务。

模块顺序 = 数据流顺序：
    splitter  →  原始文本切成块
    tokenizer →  块切成词（检索用）
    bm25      →  给「问题 vs 块」打分
    index     →  倒排索引（从 DB 加载 chunks）
    retriever →  取 Top-K
    prompts   →  拼上下文
    generator →  调模型
"""
