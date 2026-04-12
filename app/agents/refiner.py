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

FOLLOWUP_SYSTEM = SYSTEM_PROMPT + """

You are updating an existing Lua script after a user's follow-up request.
Preserve the existing correct behavior unless the user explicitly asks to change it.
Apply the requested modification to the current code and return the COMPLETE updated Lua code
inside ```lua ... ``` fences.
No explanations, no comments — only the final Lua code."""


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


async def apply_followup(prompt: str, code: str, var_map: dict) -> str:
    """
    Update existing code based on a follow-up user instruction.
    """
    var_info = "\n".join(f"  {p}: {i.get('type','?')}" for p, i in var_map.items())

    user_msg = (
        f"Follow-up request:\n{prompt}\n\n"
        f"Variables:\n{var_info or '  (none)'}\n\n"
        f"Current code:\n```lua\n{code}\n```\n\n"
        "Update the current code to satisfy the follow-up while preserving existing behavior. "
        "Output the full updated Lua code inside ```lua ... ``` fences:"
    )

    raw = await ollama_client.generate(
        system=FOLLOWUP_SYSTEM,
        user=user_msg,
        temperature=0.1,
        think=False,
    )

    result = _extract_code(raw)
    if not result.strip():
        log.warning("followup_refiner", msg="empty extraction", raw_preview=raw[:200])
    return result
