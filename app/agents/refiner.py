"""
Agent 7b: Refiner — fix code using real error from validator or runtime tester.
"""

import structlog

from app.agents import ollama_client
from app.agents.code_generator import _extract_code
from app.knowledge.lua_constraints import SYSTEM_PROMPT

log = structlog.get_logger()

REFINER_SYSTEM = SYSTEM_PROMPT + """

You are fixing a Lua code error. Study the error carefully and fix ONLY the problem.
Output the COMPLETE corrected Lua code inside ```lua ... ``` fences.
No explanations, no comments about the fix — only the corrected code."""


async def refine(prompt: str, code: str, error: str, var_map: dict) -> str:
    """
    Fix code based on error message (from luac or lua runtime).
    """
    var_info = "\n".join(f"  {p}: {i.get('type','?')}" for p, i in var_map.items())

    user_msg = (
        f"Task: {prompt}\n\n"
        f"Variables:\n{var_info or '  (none)'}\n\n"
        f"Broken code:\n```lua\n{code}\n```\n\n"
        f"Error:\n{error}\n\n"
        "Output the fixed Lua code inside ```lua ... ``` fences:"
    )

    raw = await ollama_client.generate(
        system=REFINER_SYSTEM,
        user=user_msg,
        temperature=0.1,
        think=False,
    )

    result = _extract_code(raw)
    if not result.strip():
        log.warning("refiner", msg="empty extraction", raw_preview=raw[:200])
    return result
