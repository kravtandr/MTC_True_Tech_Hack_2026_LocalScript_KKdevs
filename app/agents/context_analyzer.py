"""
Agent 0: Context Analyzer — deterministic JSON parser.
Extracts wf.vars and wf.initVariables paths and types from embedded JSON context.
No LLM call required.
"""

import json
import re
from typing import Any, Optional


def analyze(prompt: str, context: Optional[dict] = None) -> dict:
    """
    Extract variable map from prompt and/or explicit context.
    Returns: {
        "var_map": {"wf.vars.emails": {"type": "array", "sample": [...]}},
        "has_context": bool,
        "raw_context": dict or None,
    }
    """
    raw_context = context or _extract_json_from_prompt(prompt)

    if not raw_context:
        return {"var_map": {}, "has_context": False, "raw_context": None}

    var_map = {}
    _flatten(raw_context, "", var_map)

    return {
        "var_map": var_map,
        "has_context": bool(var_map),
        "raw_context": raw_context,
    }


def _extract_json_from_prompt(prompt: str) -> Optional[dict]:
    """Try to find and parse JSON embedded in the prompt text."""
    # Look for JSON blocks in prompt
    patterns = [
        r"```json\s*([\s\S]+?)\s*```",
        r"```\s*([\s\S]+?)\s*```",
        r"(\{[\s\S]+\})",
    ]
    for pattern in patterns:
        matches = re.findall(pattern, prompt)
        for match in matches:
            try:
                data = json.loads(match.strip())
                if isinstance(data, dict):
                    return data
            except (json.JSONDecodeError, ValueError):
                continue
    return None


def _flatten(obj: Any, prefix: str, result: dict) -> None:
    """Recursively flatten JSON to dotted paths with type info."""
    if isinstance(obj, dict):
        for key, value in obj.items():
            new_prefix = f"{prefix}.{key}" if prefix else key
            _flatten(value, new_prefix, result)
    elif isinstance(obj, list):
        # This is an array — record it
        if prefix:
            elem_type = _infer_element_type(obj)
            result[prefix] = {
                "type": "array",
                "element_type": elem_type,
                "length": len(obj),
                "sample": obj[:2] if obj else [],
            }
        # Also recurse into first element if it's a dict
        if obj and isinstance(obj[0], dict):
            _flatten(obj[0], prefix, result)
    else:
        if prefix:
            result[prefix] = {
                "type": _type_name(obj),
                "sample": obj,
            }


def _type_name(value: Any) -> str:
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "number"
    if isinstance(value, float):
        return "number"
    if isinstance(value, str):
        return "string"
    if value is None:
        return "nil"
    return "unknown"


def _infer_element_type(lst: list) -> str:
    if not lst:
        return "unknown"
    first = lst[0]
    if isinstance(first, dict):
        return "table"
    return _type_name(first)


def build_lua_context(raw_context: dict) -> str:
    """
    Build Lua code that sets up wf and _utils stubs for runtime testing.
    """
    if not raw_context:
        return ""

    ctx_json = json.dumps(raw_context, ensure_ascii=False)

    lua_stub = f"""
-- Test harness setup
local cjson = require and pcall(require, 'cjson') and require('cjson') or nil
local _utils = {{
  array = {{
    new = function() return {{}} end,
    markAsArray = function(arr) return arr end
  }}
}}
local wf = {_json_to_lua_table(raw_context)}
"""
    return lua_stub


def _json_to_lua_table(obj: Any, indent: int = 0) -> str:
    """Convert Python object to Lua table literal."""
    pad = "  " * indent
    inner = "  " * (indent + 1)

    if obj is None:
        return "nil"
    if isinstance(obj, bool):
        return "true" if obj else "false"
    if isinstance(obj, (int, float)):
        return str(obj)
    if isinstance(obj, str):
        escaped = obj.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
        return f'"{escaped}"'
    if isinstance(obj, list):
        if not obj:
            return "{}"
        items = [f"{inner}{_json_to_lua_table(v, indent+1)}" for v in obj]
        return "{\n" + ",\n".join(items) + f"\n{pad}}}"
    if isinstance(obj, dict):
        if not obj:
            return "{}"
        items = []
        for k, v in obj.items():
            key = f'["{k}"]' if not k.isidentifier() else k
            items.append(f"{inner}{key} = {_json_to_lua_table(v, indent+1)}")
        return "{\n" + ",\n".join(items) + f"\n{pad}}}"
    return "nil"
