"""
Shared Ollama HTTP client for all agents.
All calls respect num_ctx=4096, num_predict=256, batch=1, parallel=1.
"""

import os
from typing import AsyncGenerator

import httpx
import structlog

log = structlog.get_logger()

OLLAMA_BASE = os.getenv("OLLAMA_BASE_URL", "http://ollama:11434")
MODEL = os.getenv("OLLAMA_MODEL", "qwen3.5:9b")
RESPONSE_TIMEOUT_SECONDS = float(os.getenv("LOCALSCRIPT_RESPONSE_TIMEOUT_SEC", "600"))

# Fixed inference parameters as required by hackathon judges:
# num_ctx=4096, num_predict=256, num_batch=1, num_parallel=1
# Note: num_parallel is a server-side Ollama env var (OLLAMA_NUM_PARALLEL),
# not a per-request option — omitted here to avoid 500 errors.
OLLAMA_OPTIONS = {
    "num_ctx": 4096,    # context window
    "num_predict": 256, # max output tokens
    "num_batch": 1,     # batch size
    "temperature": 0.1,
    "top_k": 20,
    "top_p": 0.95,
}

_client: httpx.AsyncClient | None = None


def get_client() -> httpx.AsyncClient:
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            base_url=OLLAMA_BASE,
            timeout=httpx.Timeout(RESPONSE_TIMEOUT_SECONDS, connect=10.0),
        )
    return _client


async def generate(
    system: str,
    user: str,
    temperature: float = 0.1,
    max_tokens: int = 256,
    think: bool = False,
) -> str:
    """Single LLM call, returns full response text.

    think=False disables Qwen3 Extended Thinking — saves tokens for short
    structured outputs (intent, critic, explain). Use think=True only for
    code generation where reasoning quality matters.
    """
    client = get_client()
    options = {**OLLAMA_OPTIONS, "temperature": temperature, "num_predict": max_tokens}

    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "stream": False,
        "think": think,
        "options": options,
    }

    log.debug("llm_request",
              think=think,
              system_preview=system[:120].replace("\n", " "),
              user_preview=user[:200].replace("\n", " "))

    resp = await client.post("/api/chat", json=payload)
    resp.raise_for_status()
    data = resp.json()
    content = data.get("message", {}).get("content", "").strip()

    log.debug("llm_response",
              think=think,
              output_preview=content[:300].replace("\n", " "),
              output_lines=len(content.splitlines()) if content else 0,
              output_empty=not bool(content.strip()))

    return content


async def stream(
    system: str,
    user: str,
    temperature: float = 0.1,
    max_tokens: int = 256,
    think: bool = False,
) -> AsyncGenerator[str, None]:
    """Streaming LLM call, yields token chunks."""
    client = get_client()
    options = {**OLLAMA_OPTIONS, "temperature": temperature, "num_predict": max_tokens}

    payload = {
        "model": MODEL,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": user},
        ],
        "stream": True,
        "think": think,
        "options": options,
    }

    import json as _json

    async with client.stream("POST", "/api/chat", json=payload) as resp:
        resp.raise_for_status()
        async for line in resp.aiter_lines():
            if not line.strip():
                continue
            try:
                data = _json.loads(line)
                token = data.get("message", {}).get("content", "")
                if token:
                    yield token
                if data.get("done"):
                    break
            except (_json.JSONDecodeError, KeyError):
                continue


async def warmup() -> bool:
    """Warm up the model by sending a tiny request."""
    try:
        result = await generate(
            system="You are a Lua code assistant.",
            user="Say OK",
            max_tokens=5,
        )
        return bool(result)
    except Exception:
        return False


async def health_check() -> dict:
    """Check Ollama service health."""
    try:
        client = get_client()
        resp = await client.get("/api/tags", timeout=5.0)
        resp.raise_for_status()
        data = resp.json()
        models = [m["name"] for m in data.get("models", [])]
        return {
            "status": "ok",
            "model": MODEL,
            "model_available": any(MODEL in m for m in models),
            "available_models": models,
        }
    except Exception as e:
        return {"status": "error", "error": str(e)}
