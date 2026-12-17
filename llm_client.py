import os
from decimal import Decimal
import requests

LLM_MODE = os.environ.get("LLM_MODE","mock")

PRICE = {
    "gpt-4o-mini": {
        "prompt": Decimal("0.15"),
        "completion": Decimal("0.60"),
    },
    "deepseek-chat": {
        "prompt": Decimal("0.28"),
        "completion": Decimal("0.42")                
    }
}
# ★ 12/17 改成 deepseek-chat：线上 LLM_MODE=real 时，默认模型必须真的是上游有的那个
#   原来是 gpt-4o-mini —— mock 模式无所谓，real 模式会发到 DeepSeek 拿到 400 → /v1/chat 502
#   （实测：gpt-4o-mini→502 / deepseek-chat→200）
DEFAULT_MODEL = "deepseek-chat"

def calc_cost(model: str, prompt_tokens: int, completion_tokens: int) -> Decimal:
    p = PRICE[model]
    return (
        prompt_tokens * p["prompt"]
        + completion_tokens * p["completion"]
    ) / Decimal("1000000")

def chat_completion(prompt: str,model: str = DEFAULT_MODEL,
                    temperature: float = 0.0) -> dict:
    if LLM_MODE == "mock":
        result = _mock_call(prompt)
    else:
        result = _real_call(prompt, model, temperature)

    result["model"] = model
    result["cost"] = calc_cost(model,
                               result["prompt_tokens"],
                               result["completion_tokens"])
    return result

def _mock_call(prompt: str) -> dict:
    return {
        "reply": f"[mock] 你说的是: {prompt}",
        "prompt_tokens": len(prompt),
        "completion_tokens": 20,
    }

def _real_call(prompt: str, model: str, temperature: float) -> dict:
    # key 在函数里读，不在模块顶层
    key = os.environ.get("DEEPSEEK_API_KEY")
    if not key:
        raise RuntimeError("DEEPSEEK_API_KEY 没设置(检查 llm_gateway/.env)")
    # 发请求： URL + 头 + 体 + 超时
    resp = requests.post(
        "https://api.deepseek.com/chat/completions",
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        },
    json={
        "model":model,
        "messages": [{"role":"user", "content": prompt}],
        "temperature": temperature,
        "stream": False
    },
    timeout=30,
)
    # 非 200 就抛异常 (chat.py 的 except 会兜住 -> 记 failed账 + 返回 502) 
    if resp.status_code != 200:
        raise RuntimeError(f"DeepSeek 返回 {resp.status_code}: {resp.text[:200]}")

    # 解析响应, 取出 chat_completion 要的3个键
    data = resp.json()
    return {
        "reply": data["choices"][0]["message"]["content"],
        "prompt_tokens": data["usage"]["prompt_tokens"],
        "completion_tokens": data["usage"]["completion_tokens"]
    }