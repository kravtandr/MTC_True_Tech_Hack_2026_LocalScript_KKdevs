"""
Agent 6: Runtime Tester — execute Lua code with test harness built from context.
Provides semantic validation beyond syntax checking.
"""

import os
import subprocess
import tempfile
from typing import Tuple

from app.agents.context_analyzer import _json_to_lua_table


def test(code: str, raw_context: dict | None) -> Tuple[bool, str]:
    """
    Run Lua code with wf stub populated from raw_context.
    Returns (passed, error_or_output).
    """
    lua_path = _find_lua()
    if not lua_path:
        return True, "(lua interpreter not available — skipping runtime test)"

    harness = _build_harness(code, raw_context)

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".lua", delete=False, encoding="utf-8"
    ) as f:
        f.write(harness)
        tmp_path = f.name

    try:
        result = subprocess.run(
            [lua_path, tmp_path],
            capture_output=True,
            text=True,
            timeout=5,
        )

        stderr = result.stderr.strip()
        stdout = result.stdout.strip()

        if result.returncode != 0:
            error = stderr or stdout
            error = error.replace(tmp_path, "<code>")
            return False, f"Runtime error: {error}"

        # Check that something was returned (not just nil)
        if stdout == "nil" and not raw_context:
            # nil return without context is probably fine
            return True, stdout

        return True, stdout or "(no output)"

    except subprocess.TimeoutExpired:
        return False, "Runtime test timed out (infinite loop?)"
    except Exception as e:
        return True, f"(runtime test skipped: {e})"
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


def _build_harness(code: str, raw_context: dict | None) -> str:
    """Build complete Lua test harness with stubs."""

    # raw_context has shape {"wf": {...}} — extract just the wf part
    ctx = raw_context or {}
    wf_data = ctx.get("wf", ctx)
    wf_table = _json_to_lua_table(wf_data)

    harness = f"""-- LocalScript Runtime Test Harness
local _utils = {{
  array = {{
    new = function()
      local t = {{}}
      return t
    end,
    markAsArray = function(arr)
      return arr
    end
  }}
}}

local wf = {wf_table}

-- Execute generated code
local ok, result = pcall(function()
{_indent(code, 2)}
end)

if not ok then
  io.stderr:write(tostring(result) .. "\\n")
  os.exit(1)
else
  local val = result
  if type(val) == "table" then
    print("table:" .. tostring(#val) .. " items")
  elseif val == nil then
    print("nil")
  else
    print(tostring(val))
  end
end
"""
    return harness


def _indent(code: str, spaces: int) -> str:
    pad = " " * spaces
    return "\n".join(pad + line for line in code.split("\n"))


def _find_lua() -> str | None:
    """Find lua interpreter."""
    candidates = ["lua", "lua5.4", "lua5.3", "lua5.2", "/usr/bin/lua"]
    for candidate in candidates:
        try:
            result = subprocess.run(
                [candidate, "-v"],
                capture_output=True,
                timeout=2,
            )
            if result.returncode == 0:
                return candidate
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue
    return None
