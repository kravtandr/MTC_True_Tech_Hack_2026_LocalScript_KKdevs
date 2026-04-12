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

    result = _parse(raw)
    log.info("final_judge",
             accepted=result["accepted"],
             comment=result["comment"] or "ok")
    return result


def _parse(raw: str) -> dict:
    import json
    import re

    matches = re.findall(r"\{[\s\S]*?\}", raw)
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

    # Fallback: accept to avoid infinite loops
    return {"accepted": True, "comment": ""}
