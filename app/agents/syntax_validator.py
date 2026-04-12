"""
Agent 5: Syntax Validator — luac -p + domain rule checks.
"""

import re
import subprocess
import tempfile
import os
from typing import Tuple


FORBIDDEN_PATTERNS = [
    (r'\$\.', "JsonPath access ($.xxx) not allowed, use direct path wf.vars.xxx"),
    (r'\brequire\s*\(', "require() not allowed in LowCode Lua"),
    # Block global library usage without rejecting harmless local variables like
    # `local os = "-"` in ISO 8601 parsing logic.
    (r'(?<![\w])io\s*(?:\.|\[)', "io library not allowed"),
    (r'(?<![\w])os\s*(?:\.|\[)', "os library not allowed"),
    (r'\bdofile\b', "dofile() not allowed"),
    (r'\bload\s*\(', "load() not allowed"),
    (r'\bloadstring\b', "loadstring() not allowed"),
]


def validate(code: str) -> Tuple[bool, str]:
    """
    Run syntax validation on Lua code.
    Returns (is_valid, error_message).
    """
    if not code or not code.strip():
        return False, "Empty code"

    # Domain rule checks
    for pattern, message in FORBIDDEN_PATTERNS:
        if re.search(pattern, code):
            return False, f"Domain rule violation: {message}"

    # Must have return statement
    if "return" not in code:
        return False, "Code must contain a 'return' statement"

    # Syntax check with luac
    syntax_ok, syntax_err = _luac_check(code)
    if not syntax_ok:
        return False, syntax_err

    return True, ""


def _luac_check(code: str) -> Tuple[bool, str]:
    """Run luac -p to check syntax."""
    luac_path = _find_luac()
    if not luac_path:
        # luac not available — skip syntax check
        return True, ""

    with tempfile.NamedTemporaryFile(
        mode="w", suffix=".lua", delete=False, encoding="utf-8"
    ) as f:
        f.write(code)
        tmp_path = f.name

    try:
        result = subprocess.run(
            [luac_path, "-p", tmp_path],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if result.returncode != 0:
            error = result.stderr.strip()
            # Clean up file path from error message for clarity
            error = error.replace(tmp_path, "<code>")
            return False, f"Syntax error: {error}"
        return True, ""
    except subprocess.TimeoutExpired:
        return False, "Syntax check timed out"
    except FileNotFoundError:
        return True, ""
    finally:
        os.unlink(tmp_path)


def _find_luac() -> str | None:
    """Find luac executable."""
    candidates = ["luac", "luac5.4", "luac5.3", "luac5.2", "/usr/bin/luac"]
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
