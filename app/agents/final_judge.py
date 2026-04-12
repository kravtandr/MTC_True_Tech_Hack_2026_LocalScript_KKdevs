"""
Agent 10 (Creative): Final Judge — last quality gate before returning response.

Compares the user's original request with the generated code and decides
whether the code actually answers what was asked. If not, returns a specific
comment that the pipeline uses to guide a fresh generation attempt.
"""

import structlog

from app.agents import ollama_client

log = structlog.get_logger()

JUDGE_SYSTEM = """You are a final quality judge for a LowCode Lua code generation system.

You receive a user's request and a generated Lua script.
Decide: does this script actually solve what the user asked for?

Criteria:
- The script must perform the operation the user described (not a different operation)
- The script must return a meaningful value (not empty, not just a variable access for an unrelated field)
- The script must be non-trivial if the task requires logic (loops, conditions, calculations)

Reply with JSON ONLY:
{
  "accepted": <true|false>,
  "comment": "<if rejected: one specific sentence describing what is wrong and what the code should do instead. If accepted: empty string>"
}

Examples of rejection:
- User asked for factorial, code returns last array element → rejected
- User asked to filter array, code just returns a variable → rejected
- User asked for counter increment, code does string concatenation → rejected

If accepted: {"accepted": true, "comment": ""}"""


async def judge(prompt: str, code: str) -> dict:
    """
    Final semantic check: does the code answer the user's request?
    Returns {accepted: bool, comment: str}.
    """
    user_msg = (
        f"User request: {prompt}\n\n"
        f"Generated code:\n```lua\n{code}\n```\n\n"
        "Does this code solve what the user asked for?"
    )

    raw = await ollama_client.generate(
        system=JUDGE_SYSTEM,
        user=user_msg,
        temperature=0.1,
        think=False,
    )

    result = _parse(raw, prompt=prompt, code=code)
    log.info("final_judge",
             accepted=result["accepted"],
             comment=result["comment"] or "ok")
    return result


def _parse(raw: str, prompt: str = "", code: str = "") -> dict:
    import json
    import re

    cleaned = _strip_fences(raw)

    try:
        data = json.loads(cleaned)
        if isinstance(data, dict) and "accepted" in data:
            return {
                "accepted": bool(data["accepted"]),
                "comment": data.get("comment", ""),
            }
    except (json.JSONDecodeError, ValueError, TypeError):
        pass

    matches = re.findall(r"\{[\s\S]*?\}", cleaned)
    for match in matches:
        try:
            data = json.loads(match)
            if "accepted" in data:
                return {
                    "accepted": bool(data["accepted"]),
                    "comment": data.get("comment", ""),
                }
        except (json.JSONDecodeError, ValueError):
            continue

    accepted = _extract_bool(cleaned, "accepted")
    if accepted is not None:
        return {
            "accepted": accepted,
            "comment": _extract_string(cleaned, "comment"),
        }

    return _fallback_verdict(prompt, code)


def _strip_fences(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith("```"):
        first_newline = cleaned.find("\n")
        if first_newline != -1:
            cleaned = cleaned[first_newline + 1:]
        if cleaned.endswith("```"):
            cleaned = cleaned[:-3]
    return cleaned.strip()


def _extract_bool(raw: str, field: str) -> bool | None:
    import re

    match = re.search(rf'"?{field}"?\s*[:=]\s*(true|false)', raw, re.IGNORECASE)
    if not match:
        return None
    return match.group(1).lower() == "true"


def _extract_string(raw: str, field: str) -> str:
    import re

    match = re.search(rf'"?{field}"?\s*[:=]\s*"([^"]*)"', raw, re.DOTALL)
    if match:
        return match.group(1).strip()
    return ""


def _fallback_verdict(prompt: str, code: str) -> dict:
    import re

    stripped = code.strip()
    if not stripped:
        return {"accepted": False, "comment": "Generated code is empty."}

    if "return" not in stripped:
        return {
            "accepted": False,
            "comment": "Generated code must return a meaningful value.",
        }

    if re.search(r'__([A-Z_]+)__|\{([a-z_]{3,})\}', stripped):
        return {
            "accepted": False,
            "comment": "Generated code still contains unresolved template placeholders.",
        }

    mismatch = _detect_obvious_mismatch(prompt, stripped)
    if mismatch:
        return {"accepted": False, "comment": mismatch}

    return {"accepted": True, "comment": ""}


def _detect_obvious_mismatch(prompt: str, code: str) -> str:
    prompt_lower = prompt.lower()
    code_lower = code.lower()

    if any(kw in prompt_lower for kw in ("последн", "get last", "last element")):
        if "[#" not in code and "table.remove" not in code_lower:
            return "The code does not clearly return the last element requested by the user."

    if any(kw in prompt_lower for kw in ("перв", "get first", "first element")):
        if "[1]" not in code:
            return "The code does not clearly return the first element requested by the user."

    if any(kw in prompt_lower for kw in ("отфильтр", "filter", "включи только")):
        has_filter_shape = (
            "_utils.array.new()" in code
            or "table.insert" in code_lower
            or "for " in code_lower
        )
        if not has_filter_shape:
            return "The code does not look like it filters a collection as requested."

    if any(kw in prompt_lower for kw in ("сумм", "sum", "итого", "total")):
        has_sum_shape = (
            "+" in code
            or "total" in code_lower
            or "sum" in code_lower
            or "tonumber" in code_lower
        )
        if not has_sum_shape:
            return "The code does not look like it computes the requested aggregate value."

    if any(kw in prompt_lower for kw in ("максим", "max", "minimum", "миним")):
        has_compare_shape = any(token in code for token in (">", "<", "math.max", "math.min"))
        if not has_compare_shape:
            return "The code does not look like it compares values for min/max as requested."

    if any(kw in prompt_lower for kw in ("колич", "длин", "count", "length", "size")):
        has_count_shape = "#" in code or "count" in code_lower
        if not has_count_shape:
            return "The code does not look like it returns the requested count/length."

    return ""
