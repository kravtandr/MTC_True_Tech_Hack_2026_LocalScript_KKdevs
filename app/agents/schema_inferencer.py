"""
Agent 0b: Schema Inferencer — LLM guesses wf.vars structure from natural language.
Used when no JSON context is provided in the prompt.
"""

from app.agents import ollama_client

SCHEMA_SYSTEM = """Given a Lua code generation request for a LowCode platform, infer the likely variable structure.
Variables live in wf.vars (workflow variables) or wf.initVariables (input variables).

IMPORTANT: Only infer variables when the request EXPLICITLY mentions a named variable, data source,
or field from a workflow context. If the task is pure computation, math, or code extension that does
NOT reference any specific variable or external data — return EMPTY inferred_vars.
Do NOT fabricate variable paths when none are implied by the request.

Reply ONLY with JSON:
{
  "inferred_vars": {
    "<full dotted path>": {"type": "<string|number|array|boolean|table>", "description": "<what it is>"}
  },
  "confidence": <float 0.0-1.0>,
  "note": "<brief explanation>"
}

Examples:
- "get last email from list" -> {"inferred_vars": {"wf.vars.emails": {"type": "array", "description": "list of email strings"}}, "confidence": 0.8, "note": "user mentions email list"}
- "increment try_count_n" -> {"inferred_vars": {"wf.vars.try_count_n": {"type": "number", "description": "counter variable"}}, "confidence": 0.9, "note": "variable name in prompt"}
- "convert recallTime to unix" -> {"inferred_vars": {"wf.initVariables.recallTime": {"type": "string", "description": "ISO 8601 datetime string"}}, "confidence": 0.9, "note": "variable name in prompt"}
- "добавь переменную с квадратом числа" -> {"inferred_vars": {}, "confidence": 0.9, "note": "pure computation, no workflow variables needed"}
- "вычисли факториал" -> {"inferred_vars": {}, "confidence": 0.9, "note": "pure math, use constants"}
- "создай функцию сортировки" -> {"inferred_vars": {}, "confidence": 0.8, "note": "generic utility, no specific data referenced"}"""


async def infer(prompt: str) -> dict:
    """Infer wf.vars structure from natural language prompt."""
    raw = await ollama_client.generate(
        system=SCHEMA_SYSTEM,
        user=f"Request: {prompt}",
        temperature=0.2,
    )

    result = _parse_schema(raw)
    if result["var_map"]:
        result["var_map"] = _validate_inferred_vars(prompt, result["var_map"])
        result["has_context"] = bool(result["var_map"])
    return result


def _parse_schema(raw: str) -> dict:
    """Parse LLM response into schema dict."""
    import json
    import re

    matches = re.findall(r"\{[\s\S]*\}", raw)
    for match in matches:
        try:
            data = json.loads(match)
            if "inferred_vars" not in data:
                continue
            inferred = data["inferred_vars"]
            return {
                "var_map": {
                    path: info for path, info in inferred.items()
                },
                "confidence": float(data.get("confidence", 0.5)),
                "note": data.get("note", ""),
                "has_context": bool(inferred),
                "raw_context": None,
                "inferred": True,
            }
        except (json.JSONDecodeError, ValueError):
            continue

    return {
        "var_map": {},
        "confidence": 0.1,
        "note": "Could not infer schema",
        "has_context": False,
        "raw_context": None,
        "inferred": True,
    }


def _validate_inferred_vars(prompt: str, var_map: dict) -> dict:
    """Drop inferred variables whose names are not grounded in the prompt.

    The LLM sometimes fabricates variable paths (e.g. ``wf.initVariables.number``
    for a prompt that says "квадрат числа" but never mentions a variable called
    ``number``).  This guard keeps only paths whose leaf name (last dotted segment)
    appears — as-is or as a case-insensitive match — somewhere in the original
    prompt text.
    """
    import re

    prompt_lower = prompt.lower()
    prompt_tokens = set(re.findall(r"[a-zA-Z_]\w*", prompt_lower))

    validated: dict = {}
    for path, info in var_map.items():
        leaf = path.rsplit(".", 1)[-1].lower()
        if leaf in prompt_tokens:
            validated[path] = info

    return validated
