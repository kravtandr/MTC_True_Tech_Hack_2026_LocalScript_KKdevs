"""
Agent 9: Formatter — wrap Lua code in lua{...}lua format and build JSON response.
"""


def format_code(code: str) -> str:
    """Wrap clean Lua code in lua{...}lua format."""
    code = code.strip()
    return f"lua{{{code}}}lua"


_RUNTIME_OUTPUT_MAX = 4096


def build_response(
    code: str,
    explanation: str = "",
    confidence: float = 1.0,
    source: str = "generated",
    pattern_name: str = "",
    similarity: float = 0.0,
    llm_calls: int = 0,
    debate_rounds: int = 0,
    retry_count: int = 0,
    kb_stats: dict | None = None,
    runtime_output: str | None = None,
    runtime_note: str | None = None,
) -> dict:
    """Build the full API response dict."""
    formatted = format_code(code)

    response = {
        "code": formatted,
        "explanation": explanation,
        "confidence": round(confidence, 4),
        "source": source,
        "meta": {
            "llm_calls": llm_calls,
            "debate_rounds": debate_rounds,
            "retry_count": retry_count,
        },
    }

    if pattern_name:
        response["meta"]["pattern"] = pattern_name

    if similarity > 0:
        response["meta"]["rag_similarity"] = round(similarity, 4)

    if kb_stats:
        response["meta"]["kb"] = kb_stats

    if runtime_note:
        response["meta"]["runtime_note"] = runtime_note

    if runtime_output is not None:
        ro = runtime_output if len(runtime_output) <= _RUNTIME_OUTPUT_MAX else (
            runtime_output[:_RUNTIME_OUTPUT_MAX] + "…"
        )
        response["meta"]["runtime_output"] = ro

    return response


def extract_raw_code(formatted: str) -> str:
    """Extract raw Lua code from lua{...}lua wrapper."""
    if formatted.startswith("lua{") and formatted.endswith("}lua"):
        return formatted[4:-4]
    return formatted
