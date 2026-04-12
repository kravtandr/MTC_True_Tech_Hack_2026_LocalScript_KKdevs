"""
Agent 5 (Creative): Critic — finds logical flaws in generated Lua code.
Part of Generator↔Critic debate loop.
Also acts as template fit gate: checks if a RAG-matched template actually
addresses the user's request before accepting it.
"""

from app.agents import ollama_client

CRITIC_SYSTEM = """You are a strict Lua code reviewer for a LowCode platform.
Find LOGICAL errors in the code (not syntax — that's already checked).

Look for:
- Wrong variable paths (should use wf.vars.xxx or wf.initVariables.xxx)
- Missing nil checks for variables that might be nil
- Wrong iteration method (ipairs vs pairs)
- Logic errors in conditions
- Off-by-one errors in array indexing
- Missing return statement
- Incorrect field names based on the task description
- Usage of non-existent _utils methods — ONLY _utils.array.new() and _utils.array.markAsArray() exist. Flag anything else (e.g. _utils.array.sum, _utils.array.filter, _utils.array.reduce, _utils.array.map). These must be replaced with explicit for loops.
- Fabricated variable paths: if the task does not mention a specific variable, the code should not reference wf.vars or wf.initVariables paths that weren't given in the Variables section
- When task expects an array/list result: MUST use _utils.array.new(), NOT plain {}. But when result is a string/number/boolean, do NOT use _utils.array.new()
- Lua truthiness: empty string "" is TRUTHY. Check for nil+empty ONLY when task says "empty or absent" for STRINGS. Do NOT add empty-string checks for boolean flags
- Wrong return type: if task asks for a string (e.g. "объедини через пробел") but code returns an array — that is critical. If task asks for boolean but code does string checks — that is critical
- String manipulation: for trimming/replacing, prefer Lua patterns (string.match, string.gsub with %s, %d, etc.) over manual character-by-character loops
- OPERATOR PRECEDENCE BUG: in Lua, `and` binds tighter than `or`. Expressions like `a == nil or a == "" and default or a` are WRONG — `and` groups first, so nil case returns `true` instead of `default`. Correct: `(a == nil or a == "") and default or a`. Flag any ternary-style `... and ... or ...` where the condition part contains `or` without parentheses
- STANDARD LIBRARY: flag manual reimplementations of built-in functions. Use table.sort() not hand-written sorting algorithms, table.concat() not manual string joining loops, math.max/math.min not manual comparisons in loops (unless iterating an array). If Lua stdlib has a function for it, the code should use it

Reply with JSON ONLY:
{
  "has_issues": <true|false>,
  "issues": ["<issue 1>", "<issue 2>"],
  "severity": "<critical|minor|none>",
  "needs_another_round": <true if critical issues remain after fixing, false if code looks correct>
}

If no issues found: {"has_issues": false, "issues": [], "severity": "none", "needs_another_round": false}"""

TEMPLATE_FIT_SYSTEM = """You are a task-matching judge for a LowCode Lua code generation system.

A user made a request. A pre-built code template was selected as a potential answer.
Your job is to decide: does this template actually solve what the user asked for?

Check:
- Does the template perform the same operation the user requested (e.g. get last element vs calculate factorial)?
- Does the template use the correct variables the user mentioned?
- Would the template return a meaningful result for this specific request?

Do NOT check syntax or style. Only check semantic fit.

Reply with JSON ONLY:
{
  "fits": <true|false>,
  "reason": "<one sentence explaining why it fits or doesn't>"
}"""


async def check_template_fit(prompt: str, code: str) -> dict:
    """
    Template fit gate: does the matched RAG template actually answer the user's request?
    Returns {fits: bool, reason: str}.
    """
    user_msg = (
        f"User request: {prompt}\n\n"
        f"Selected template:\n```lua\n{code}\n```\n\n"
        "Does this template solve what the user asked for?"
    )

    raw = await ollama_client.generate(
        system=TEMPLATE_FIT_SYSTEM,
        user=user_msg,
        temperature=0.1,
        think=False,
    )

    return _parse_fit(raw, prompt=prompt, code=code)


def _parse_fit(raw: str, prompt: str = "", code: str = "") -> dict:
    import json
    import re

    cleaned = _strip_fences(raw)

    try:
        data = json.loads(cleaned)
        if isinstance(data, dict) and "fits" in data:
            return {
                "fits": bool(data["fits"]),
                "reason": data.get("reason", ""),
            }
    except (json.JSONDecodeError, ValueError, TypeError):
        pass

    matches = re.findall(r"\{[\s\S]*?\}", cleaned)
    for match in matches:
        try:
            data = json.loads(match)
            if "fits" in data:
                return {
                    "fits": bool(data["fits"]),
                    "reason": data.get("reason", ""),
                }
        except (json.JSONDecodeError, ValueError):
            continue

    fits = _extract_bool(cleaned, "fits")
    if fits is not None:
        return {
            "fits": fits,
            "reason": _extract_string(cleaned, "reason"),
        }

    return _fallback_template_fit(prompt, code)


async def review(prompt: str, code: str, var_map: dict) -> dict:
    """
    Review generated code for logical flaws.
    Returns {has_issues, issues, severity}.
    """
    var_info = "\n".join(f"  {p}: {i.get('type','?')}" for p, i in var_map.items())

    user_msg = (
        f"Task: {prompt}\n\n"
        f"Variables available:\n{var_info or '  (none provided)'}\n\n"
        f"Code to review:\n```lua\n{code}\n```\n\n"
        "Find logical errors:"
    )

    raw = await ollama_client.generate(
        system=CRITIC_SYSTEM,
        user=user_msg,
        temperature=0.1,
        think=False,  # structured JSON output — no thinking needed
    )

    return _parse_review(raw, prompt=prompt, code=code, var_map=var_map)


def _parse_review(raw: str, prompt: str = "", code: str = "", var_map: dict | None = None) -> dict:
    """Parse critic response."""
    import json
    import re

    cleaned = _strip_fences(raw)

    try:
        data = json.loads(cleaned)
        if isinstance(data, dict) and "has_issues" in data:
            has_issues = bool(data.get("has_issues", False))
            severity = data.get("severity", "none")
            return {
                "has_issues": has_issues,
                "issues": data.get("issues", []),
                "severity": severity,
                "needs_another_round": bool(data.get("needs_another_round", False))
                    and has_issues
                    and severity == "critical",
            }
    except (json.JSONDecodeError, ValueError, TypeError):
        pass

    matches = re.findall(r"\{[\s\S]*?\}", cleaned)
    for match in matches:
        try:
            data = json.loads(match)
            has_issues = bool(data.get("has_issues", False))
            severity = data.get("severity", "none")
            return {
                "has_issues": has_issues,
                "issues": data.get("issues", []),
                "severity": severity,
                # Only continue if critic explicitly requests it and issues are critical
                "needs_another_round": bool(data.get("needs_another_round", False))
                    and has_issues
                    and severity == "critical",
            }
        except (json.JSONDecodeError, ValueError):
            continue

    has_issues = _extract_bool(cleaned, "has_issues")
    if has_issues is not None:
        severity = _extract_string(cleaned, "severity") or ("critical" if has_issues else "none")
        issues = _extract_string_list(cleaned, "issues")
        return {
            "has_issues": has_issues,
            "issues": issues,
            "severity": severity,
            "needs_another_round": has_issues and severity == "critical",
        }

    return _fallback_review(prompt, code, var_map or {})


async def fix_with_critique(
    prompt: str,
    code: str,
    issues: list[str],
    var_map: dict,
) -> str:
    """
    Generator revision: fix code based on critic's feedback.
    """
    from app.knowledge.lua_constraints import SYSTEM_PROMPT
    from app.agents.code_generator import _extract_code

    issues_text = "\n".join(f"- {issue}" for issue in issues)
    var_info = "\n".join(f"  {p}: {i.get('type','?')}" for p, i in var_map.items())

    user_msg = (
        f"Task: {prompt}\n\n"
        f"Variables:\n{var_info or '  (none)'}\n\n"
        f"Previous code (has issues):\n```lua\n{code}\n```\n\n"
        f"Issues found by reviewer:\n{issues_text}\n\n"
        "Fix the code. Output corrected Lua only:"
    )

    raw = await ollama_client.generate(
        system=SYSTEM_PROMPT,
        user=user_msg,
        temperature=0.15,
        think=False,
    )

    return _extract_code(raw)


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


def _extract_string_list(raw: str, field: str) -> list[str]:
    import re

    match = re.search(rf'"?{field}"?\s*[:=]\s*\[(.*?)\]', raw, re.DOTALL)
    if not match:
        return []
    return [item.strip() for item in re.findall(r'"([^"]+)"', match.group(1))]


def _fallback_template_fit(prompt: str, code: str) -> dict:
    issues = _fallback_review(prompt, code, {})
    fits = not issues["has_issues"]
    reason = "" if fits else "; ".join(issues["issues"][:2]) or "template fit could not be validated"
    return {"fits": fits, "reason": reason}


def _fallback_review(prompt: str, code: str, var_map: dict) -> dict:
    import re

    issues: list[str] = []
    stripped = code.strip()

    if not stripped:
        issues.append("generated code is empty")

    if "return" not in stripped:
        issues.append("missing return statement")

    if re.search(r'__([A-Z_]+)__|\{([a-z_]{3,})\}', stripped):
        issues.append("code contains unresolved template placeholders")

    bad_utils = re.findall(r'_utils\.array\.(?!new\b|markAsArray\b)([A-Za-z_]\w*)', stripped)
    if bad_utils:
        issues.append("code uses unsupported _utils.array helpers")

    if re.search(r'(?<![\w])(?:require\s*\(|io\s*(?:\.|\[)|os\s*(?:\.|\[)|dofile\b|loadstring\b|load\s*\()', stripped):
        issues.append("code uses forbidden libraries or loaders")

    refs = _extract_wf_refs(stripped)
    invalid_refs = [ref for ref in refs if not _is_allowed_ref(ref, var_map)]
    if invalid_refs:
        issues.append(f"code references variables not grounded in context: {', '.join(sorted(set(invalid_refs))[:3])}")

    prompt_lower = prompt.lower()
    code_lower = stripped.lower()
    if any(kw in prompt_lower for kw in ("отфильтр", "filter")):
        has_filter_shape = "_utils.array.new()" in stripped or "table.insert" in code_lower
        if not has_filter_shape:
            issues.append("filter task does not build a filtered result collection")

    if any(kw in prompt_lower for kw in ("последн", "get last")) and "[#" not in stripped:
        issues.append("last-element task does not clearly access the last array item")

    if any(kw in prompt_lower for kw in ("сумм", "sum", "итого", "total")):
        has_sum_shape = "+" in stripped or "tonumber" in code_lower
        if not has_sum_shape:
            issues.append("sum task does not look like an aggregation")

    has_issues = bool(issues)
    return {
        "has_issues": has_issues,
        "issues": issues,
        "severity": "critical" if has_issues else "none",
        "needs_another_round": False,
    }


def _extract_wf_refs(code: str) -> list[str]:
    import re

    return re.findall(r'\bwf\.(?:vars|initVariables)(?:\.[A-Za-z_]\w*)+', code)


def _is_allowed_ref(ref: str, var_map: dict) -> bool:
    if not var_map:
        return True

    for path in var_map:
        if ref == path or ref.startswith(path + ".") or path.startswith(ref + "."):
            return True
    return False
