"""
Clarification Agent — generate focused question when confidence is too low.
Used in /chat endpoint for multi-turn conversations.
"""

from app.agents import ollama_client

CLARIFY_SYSTEM = """You help clarify Lua code generation requests for a LowCode platform.
When a request is ambiguous, ask ONE focused question to get the missing information.

Typical clarifications:
- Variable location: "wf.vars or wf.initVariables?"
- Variable name: "What is the exact variable name?"
- Operation specifics: "Which fields to keep/remove?"
- Array structure: "Is items always an array or sometimes a single object?"

Output: just the question in Russian, nothing else. Be brief (1 sentence)."""


async def clarify(prompt: str, intent: dict, var_map: dict) -> str:
    """Generate a clarifying question for an ambiguous request."""
    confidence = intent.get("confidence", 0.5)
    var_info = "\n".join(f"  {p}" for p in var_map) if var_map else "  (none provided)"

    user_msg = (
        f"Request: {prompt}\n"
        f"Confidence: {confidence}\n"
        f"Detected variables: {var_info}\n"
        "What clarifying question should I ask?"
    )

    try:
        question = await ollama_client.generate(
            system=CLARIFY_SYSTEM,
            user=user_msg,
            temperature=0.4,
            max_tokens=60,
        )
        return question.strip()
    except Exception:
        return "Уточните, в каком поле wf.vars хранятся данные для этой операции?"


def needs_clarification(intent: dict, var_map: dict) -> bool:
    """Determine if clarification is needed."""
    confidence = intent.get("confidence", 1.0)
    op_type = intent.get("op_type", "other")

    # Low confidence and no context
    if confidence < 0.5 and not var_map:
        return True

    # Unknown operation without any context
    if op_type == "other" and not var_map:
        return True

    return False
