def build_prompt(question: str, hits: list[dict]) -> str:
    blocks = []
    for i, h in enumerate(hits, 1):
        blocks.append(
            "[{}] 《{}》第 {} 块\n{}".format(
                i, h["doc_title"], h["chunk_idx"], h["text_snippet"]
            )
        )
    material = "\n\n".join(blocks)

    return(
        "你是文档问答助手。只根据下面提供的资料回答问题，不要编造。\n"
        "如果资料里找不到答案，就回答「文档中没有提到」。\n"
        "\n=== 资料 ===\n"
        + material + "\n"
        "=== 资料结束 ===\n"
        "\n问题：" + question + "\n"
        "\n回答要求：简洁准确，并在用到资料的地方标注编号，例如 [1]。"
    )