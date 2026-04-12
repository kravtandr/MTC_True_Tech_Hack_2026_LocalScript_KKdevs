"""
Agent 1: Intent Extractor — LLM call to extract structured intent from prompt.
Returns: {op_type, complexity, confidence, var_hints}
"""

from app.agents import ollama_client


INTENT_SYSTEM = """Extract intent from a Lua code generation request. Reply ONLY with JSON, no extra text.

JSON schema:
{
  "op_type": "<one of: last_element|first_element|array_length|counter|filter_array|clear_fields|iso8601|ensure_array|unix_timestamp|sum_array|max_in_array|min_in_array|string_join|string_trim|string_upper|string_lower|string_contains|string_replace|sort_array|to_number|to_string|null_coalesce|math_op|extend_code|other>",
  "complexity": "<simple|complex>",
  "confidence": <float 0.0-1.0>,
  "var_hints": ["<variable name hints from the request>"],
  "needs_context": <true if request mentions specific variables without providing JSON>
}

Rules:
- simple: single expression or short loop, fits in ~10 lines
- complex: multiple functions, datetime parsing, >15 lines expected
- confidence: how sure you are about op_type (1.0 = certain)"""


async def extract(prompt: str, context_available: bool = False) -> dict:
    """Extract structured intent from natural language prompt."""
    user_msg = f"Request: {prompt}\nContext available: {context_available}"

    raw = await ollama_client.generate(
        system=INTENT_SYSTEM,
        user=user_msg,
        temperature=0.1,
    )

    return _parse_intent(raw, prompt)


def _parse_intent(raw: str, prompt: str) -> dict:
    """Parse LLM JSON response with fallback."""
    import json
    import re

    # Try to extract JSON from response
    matches = re.findall(r"\{[\s\S]*?\}", raw)
    for match in matches:
        try:
            data = json.loads(match)
            return {
                "op_type": data.get("op_type", "other"),
                "complexity": data.get("complexity", "simple"),
                "confidence": float(data.get("confidence", 0.5)),
                "var_hints": data.get("var_hints", []),
                "needs_context": data.get("needs_context", False),
            }
        except (json.JSONDecodeError, ValueError):
            continue

    # Fallback: keyword-based heuristic
    prompt_lower = prompt.lower()
    complexity = "complex" if any(
        kw in prompt_lower for kw in ["iso 8601", "unix", "timestamp", "функци", "function", "парс"]
    ) else "simple"

    return {
        "op_type": "other",
        "complexity": complexity,
        "confidence": 0.4,
        "var_hints": [],
        "needs_context": False,
    }
