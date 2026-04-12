"""
Agent 8 (Creative): Explainability — generate Russian explanation of the code.
"""

from app.agents import ollama_client

EXPLAIN_SYSTEM = """You explain Lua code in Russian for non-technical users of a LowCode platform.
Write ONE sentence only. Be concise and clear. No Lua syntax in the explanation.
Example: "Возвращает последний элемент из списка email-адресов."
Output: just the sentence, nothing else."""


async def explain(prompt: str, code: str) -> str:
    """Generate a one-sentence Russian explanation of what the code does."""
    user_msg = f"Task: {prompt}\nCode:\n```lua\n{code}\n```\nExplain in one Russian sentence:"

    try:
        raw = await ollama_client.generate(
            system=EXPLAIN_SYSTEM,
            user=user_msg,
            temperature=0.3,
            max_tokens=80,
        )
        # Take first sentence only
        raw = raw.strip()
        if "." in raw:
            raw = raw[:raw.index(".") + 1]
        return raw
    except Exception:
        return "Код сгенерирован успешно."
