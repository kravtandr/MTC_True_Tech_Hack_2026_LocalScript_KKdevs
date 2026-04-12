"""
Agent 4b: Planner — for complex tasks, generate function signatures before chunked generation.
"""

from app.agents import ollama_client

PLANNER_SYSTEM = """You are a Lua code architect. For the given task, list the functions needed.
Output ONLY a JSON array of function signatures (no implementation):
["function_signature_1", "function_signature_2", "main_expression"]

Rules:
- Keep to minimum necessary functions
- Last item should be the main return expression or entry function call
- Max 4 items total (stay within token budget)
- Use Lua syntax for signatures"""


async def plan(prompt: str, var_map: dict) -> list[str]:
    """Generate implementation plan as list of function signatures."""
    var_info = "\n".join(f"  {p}: {i.get('type','?')}" for p, i in var_map.items())

    raw = await ollama_client.generate(
        system=PLANNER_SYSTEM,
        user=f"Task: {prompt}\nVariables:\n{var_info or '  none'}\nList functions needed:",
        temperature=0.1,
    )

    return _parse_plan(raw, prompt)


def _parse_plan(raw: str, prompt: str) -> list[str]:
    """Parse LLM plan response."""
    import json
    import re

    # Try JSON array
    matches = re.findall(r'\[[\s\S]*?\]', raw)
    for match in matches:
        try:
            plan = json.loads(match)
            if isinstance(plan, list) and plan:
                return [str(item) for item in plan[:4]]
        except (json.JSONDecodeError, ValueError):
            continue

    # Fallback: numbered list
    lines = [l.strip() for l in raw.split('\n') if l.strip()]
    items = []
    for line in lines:
        cleaned = re.sub(r'^[\d\.\-\*]\s*', '', line).strip()
        if cleaned and len(cleaned) > 3:
            items.append(cleaned)

    return items[:4] if items else [f"-- implement: {prompt[:50]}"]
