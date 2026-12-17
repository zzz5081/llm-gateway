from rag.prompts import build_prompt
from llm_client import chat_completion

RAG_MODEL = "deepseek-chat"

def generate_answer(question: str, hits: list[dict]) -> dict:
    prompt = build_prompt(question,hits)
    res = chat_completion(prompt = prompt,model=RAG_MODEL)
    return res
