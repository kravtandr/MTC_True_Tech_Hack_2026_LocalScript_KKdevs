"""
Agent 4: Code Generator — simple (1 call) and chunked (N calls) generation.
"""

import re
from typing import AsyncGenerator, Optional, Tuple

from app.agents import ollama_client
from app.knowledge.lua_constraints import SYSTEM_PROMPT

# Max follow-up calls per chunk to handle truncation within 256-token limit
_MAX_CONTINUATION_CALLS = 2


async def generate_simple(
    prompt: str,
    var_map: dict,
    example: Optional[dict] = None,
    stream_cb=None,
    history: Optional[list] = None,
) -> str:
    """
    Single LLM call for simple tasks.
    stream_cb: optional async callable(token: str) for streaming.
    history: optional conversation history for multi-turn context.
    """
    user_msg = _build_user_message(prompt, var_map, example, history)

    if stream_cb:
        code_tokens = []
        async for token in ollama_client.stream(
            system=SYSTEM_PROMPT,
            user=user_msg,
            temperature=0.15,
            think=False,
        ):
            code_tokens.append(token)
            await stream_cb(token)
        return _extract_code("".join(code_tokens))
    else:
        raw = await ollama_client.generate(
            system=SYSTEM_PROMPT,
            user=user_msg,
            temperature=0.15,
            think=False,
        )
        return _extract_code(raw)


async def generate_chunked(
    prompt: str,
    var_map: dict,
    plan: list[str],
    example: Optional[dict] = None,
    stream_cb=None,
    history: Optional[list] = None,
) -> Tuple[str, int]:
    """
    Chunked generation: implement each function from the plan separately.
    Each chunk is validated for syntactic completeness; truncated chunks
    get a follow-up continuation call (within the 256-token limit).

    Returns (assembled_code, total_llm_calls).
    """
    chunks: list[str] = []
    llm_calls = 0
    context_so_far = ""

    for i, func_sig in enumerate(plan):
        if i == 0:
            chunk_prompt = (
                f"Task: {prompt}\n\n"
                f"Implement ONLY this part ({i+1}/{len(plan)}):\n{func_sig}\n"
                f"Variables: {_var_map_str(var_map)}\n"
                "Rules: each block must be complete (close every 'function'/'if'/'for' with 'end').\n"
                "Output: raw Lua only, no comments."
            )
        else:
            chunk_prompt = (
                f"Task: {prompt}\n\n"
                f"Code so far:\n```lua\n{context_so_far}\n```\n\n"
                f"Add ONLY part {i+1}/{len(plan)}:\n{func_sig}\n"
                "Close all blocks. Output: raw Lua only."
            )

        raw = await ollama_client.generate(
            system=SYSTEM_PROMPT,
            user=chunk_prompt,
            temperature=0.15,
            think=False,
        )
        llm_calls += 1
        chunk = _extract_code(raw)

        # --- Truncation repair: if chunk looks incomplete, request continuation ---
        for _ in range(_MAX_CONTINUATION_CALLS):
            if _is_syntactically_complete(chunk):
                break
            continuation_prompt = (
                f"The following Lua code is incomplete (blocks not closed):\n"
                f"```lua\n{chunk}\n```\n"
                "Complete it: add only the missing closing statements (end/return). "
                "Output the FULL corrected code, raw Lua only."
            )
            raw_cont = await ollama_client.generate(
                system=SYSTEM_PROMPT,
                user=continuation_prompt,
                temperature=0.1,
                think=False,
            )
            llm_calls += 1
            candidate = _extract_code(raw_cont)
            if candidate:
                chunk = candidate

        chunks.append(chunk)
        context_so_far = "\n".join(chunks)

        if stream_cb:
            await stream_cb(chunk + "\n")

    return "\n".join(chunks), llm_calls


async def stream_generate(
    prompt: str,
    var_map: dict,
    example: Optional[dict] = None,
) -> AsyncGenerator[str, None]:
    """Async generator for streaming code generation."""
    user_msg = _build_user_message(prompt, var_map, example)
    async for token in ollama_client.stream(
        system=SYSTEM_PROMPT,
        user=user_msg,
        temperature=0.15,
        think=True,
    ):
        yield token


def _build_user_message(
    prompt: str,
    var_map: dict,
    example: Optional[dict],
    history: Optional[list] = None,
) -> str:
    parts = []

    # Include recent conversation turns so the model has multi-turn context.
    # Keep last 4 messages (2 exchanges). Code from assistant is included
    # in full (cleaned of lua{...}lua wrappers); user messages are trimmed
    # to save context window budget.
    if history:
        recent = history[-4:]
        history_lines = []
        for m in recent:
            role = m.get("role", "user").capitalize()
            content = str(m.get("content", ""))
            if role == "Assistant" and content.startswith("lua{") and content.endswith("}lua"):
                clean_code = content[4:-4].strip()
                history_lines.append(f"Assistant (previous code):\n```lua\n{clean_code}\n```")
            else:
                history_lines.append(f"{role}: {content[:200]}")
        if history_lines:
            parts.append("Previous turns:\n" + "\n".join(history_lines))

    if example:
        parts.append(
            f"Example:\nRequest: {example.get('document', '')}\n"
            f"Code:\n```lua\n{example.get('code', '')}\n```\n"
        )

    parts.append(f"Request: {prompt}")

    if var_map:
        parts.append(f"Variables:\n{_var_map_str(var_map)}")
    else:
        parts.append("Variables: NONE — use literal constants only, do NOT reference wf.vars or wf.initVariables")

    parts.append("Generate Lua code:")
    return "\n\n".join(parts)


def _is_syntactically_complete(code: str) -> bool:
    """
    Heuristic check: count block-opening keywords vs 'end' closers.
    Returns True if the code looks structurally balanced.
    Also flags obvious truncation patterns (trailing comma, open paren, etc.).
    """
    if not code or not code.strip():
        return False

    openers = len(re.findall(
        r'\b(function|if|for|while|repeat)\b', code
    ))
    # 'then', 'do' don't need their own 'end'; only block starters do
    # but 'if' needs one 'end', 'for'/'while'/'repeat' each need one 'end',
    # 'function' needs one 'end'
    closers = len(re.findall(r'\bend\b', code))

    if closers < openers:
        return False

    # Truncation signals: code ends mid-expression
    stripped = code.rstrip()
    truncation_endings = (',', '..', '(', '+', '-', '*', '/', '=', 'and', 'or', 'not', 'then', 'do')
    if any(stripped.endswith(t) for t in truncation_endings):
        return False

    return True


def _var_map_str(var_map: dict) -> str:
    lines = []
    for path, info in var_map.items():
        t = info.get("type", "unknown")
        sample = info.get("sample")
        line = f"  {path}: {t}"
        if sample is not None and not isinstance(sample, (dict, list)):
            line += f" = {repr(sample)}"
        lines.append(line)
    return "\n".join(lines) if lines else "  (no variables detected)"


def _extract_code(raw: str) -> str:
    """Extract clean Lua code from LLM response.

    Priority:
    1. Fenced ```lua ... ``` block  — most reliable signal
    2. Generic ``` ... ``` block
    3. Line-by-line heuristic scan  — fallback for raw output
    """
    # 1. Prefer explicit ```lua ... ``` fences
    lua_block = re.search(r"```lua\s*\n(.*?)```", raw, re.DOTALL)
    if lua_block:
        return lua_block.group(1).strip()

    # 2. Generic fenced block (model may omit "lua" tag)
    generic_block = re.search(r"```\w*\s*\n(.*?)```", raw, re.DOTALL)
    if generic_block:
        candidate = generic_block.group(1).strip()
        if candidate:
            return candidate

    # 3. Strip stray fence markers and apply line-by-line scan
    cleaned = re.sub(r"```\w*", "", raw).strip()

    lines = cleaned.split("\n")
    code_lines = []
    started = False

    lua_starters = [
        "return", "local ", "function ", "if ", "for ", "while ",
        "repeat", "wf.", "_utils.", "result", "DATUM", "TIME",
    ]
    prose_starters = ("Here", "This", "The", "I ", "Note", "#", "//", "--")

    for line in lines:
        stripped = line.strip()
        if not started:
            if any(stripped.startswith(s) for s in lua_starters) or (
                stripped and not stripped.startswith(prose_starters)
            ):
                started = True
                code_lines.append(line)
        else:
            code_lines.append(line)

    result = "\n".join(code_lines).strip()
    # Final fallback: return whatever we got, even if messy
    return result if result else cleaned
