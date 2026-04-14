"""
Main Pipeline Orchestrator — routes requests through agents.

Flow:
  Context Analyzer → Schema Inferencer? → Intent Extractor
  → Pattern Matcher → RAG Retriever → Template Match?
  → Planner? → Code Generator → Critic Debate
  → Syntax Validator → Runtime Tester → Refiner?
  → Explainability → Self-Learning → Formatter
"""

import asyncio
from typing import Any, AsyncGenerator, Callable, Optional

import structlog

from app.agents import (
    clarification,
    code_generator,
    context_analyzer,
    critic,
    explainability,
    final_judge,
    formatter,
    intent_extractor,
    ollama_client,
    planner,
    rag_retriever,
    refiner,
    runtime_tester,
    schema_inferencer,
    self_learner,
    syntax_validator,
)
from app.knowledge.hardcoded_patterns import match_pattern

log = structlog.get_logger()

# Keywords that signal the user is asking about *previous* results,
# not requesting new code generation.
_CONVERSATION_KEYWORDS = (
    "объясни", "поясни", "объясн", "поясн",
    "что делает", "как работает", "что значит", "зачем", "почему",
    "каждую строк", "каждой строк", "построчно", "по строкам", "по шагам",
    "что это", "опиши", "расскажи", "расшифруй",
    "что мы делали", "что было", "какой код", "покажи ещё раз",
    "explain", "what does", "how does", "describe", "each line",
    "what is", "what was",
)

def _is_conversational(prompt: str, history: list | None) -> bool:
    """True when the request is a question about previous output, not new code."""
    if not history:
        return False
    prompt_lower = prompt.lower()
    return any(kw in prompt_lower for kw in _CONVERSATION_KEYWORDS)


_FOLLOWUP_KEYWORDS = (
    "измени", "поменяй", "замени", "добавь", "убери", "удали",
    "исправь", "поправ", "перепиш", "допиш", "дополни", "доработ",
    "обнови", "модифицир", "рефактор", "оптимизир",
    "переделай", "сделай так", "сделай чтобы", "теперь",
    "ещё", "еще", "также", "а если", "а что если",
    "вместо", "другой", "иначе", "по-другому",
    "change", "modify", "add", "remove", "fix", "update", "refactor",
    "now", "also", "instead", "rewrite",
)

_CORRECTION_KEYWORDS = (
    "не работает", "не так", "неправильно", "ошибка", "error", "exception",
    "сломался", "падает", "упал", "не то", "неверно", "некорректно",
    "исправь ошибку", "fix error", "runtime error", "не тот результат",
    "выдаёт", "выдает", "возвращает не то", "неправильный результат",
    "traceback", "stack trace", "attempt to", "nil value",
)


def _extract_last_assistant_code(history: list | None) -> str:
    """Return the most recent raw Lua code from assistant history."""
    if not history:
        return ""

    for msg in reversed(history):
        content = msg.get("content", "")
        if msg.get("role") == "assistant" and content.startswith("lua{") and content.endswith("}lua"):
            return content[4:-4].strip()

    return ""


def _detect_error_correction(
    prompt: str, history: list | None,
) -> tuple[bool, str, str]:
    """Detect when user is reporting a runtime error or wrong output.

    Returns (is_correction, error_context, previous_code).
    When True, the pipeline routes directly to refiner with the error.
    """
    if not history:
        return False, "", ""

    prompt_lower = prompt.lower()
    if not any(kw in prompt_lower for kw in _CORRECTION_KEYWORDS):
        return False, "", ""

    prev_code = _extract_last_assistant_code(history)
    if prev_code:
        return True, prompt, prev_code

    return False, "", ""


def _detect_code_followup(
    prompt: str, history: list | None,
) -> tuple[bool, str, str]:
    """Detect when the user wants to modify/extend previously generated code.

    If the last assistant message in *history* is Lua code and the current
    *prompt* looks like a follow-up instruction (contains modification verbs
    or is very short / lacks a full task description), the original code is
    injected into the prompt so the generator can work with it.

    Returns ``(True, enriched_prompt, previous_code)`` or
    ``(False, prompt, "")``.
    """
    if not history or len(history) < 2:
        return False, prompt, ""

    prev_code = _extract_last_assistant_code(history)

    if not prev_code:
        return False, prompt, ""

    # Heuristic: is this a follow-up rather than a brand-new task?
    prompt_lower = prompt.lower().strip()

    has_followup_keyword = any(kw in prompt_lower for kw in _FOLLOWUP_KEYWORDS)
    is_short = len(prompt_lower.split()) <= 10

    if not has_followup_keyword and not is_short:
        return False, prompt, ""

    enriched = (
        f"Текущий код (Lua), сгенерированный ранее:\n"
        f"```lua\n{prev_code}\n```\n\n"
        f"Запрос пользователя: {prompt}"
    )
    return True, enriched, prev_code


def _merge_clarification_context(
    prompt: str, history: list | None,
) -> tuple[bool, str]:
    """Detect when the user is replying to a clarification question.

    Walks backwards through *history* collecting all consecutive clarification
    exchanges (assistant question → user answer) until the original user
    request is found.  Returns ``(True, enriched_prompt)`` with the full
    chain merged, or ``(False, prompt)`` if no clarification context exists.
    """
    if not history or len(history) < 2:
        return False, prompt

    # Last history entry must be an assistant clarification (not code)
    if history[-1].get("role") != "assistant":
        return False, prompt
    last_text = history[-1].get("content", "")
    if last_text.startswith("lua{"):
        return False, prompt

    original_question: str | None = None
    qa_parts: list[str] = []

    i = len(history) - 1  # points at the latest assistant clarification
    answer = prompt        # the user's current reply (not yet in history)

    while i >= 1:
        asst = history[i]
        user = history[i - 1]

        if asst.get("role") != "assistant" or user.get("role") != "user":
            break
        a_text = asst.get("content", "")
        if a_text.startswith("lua{"):
            break

        u_text = user.get("content", "")
        qa_parts.insert(0, f"Уточнение: {a_text}\nОтвет: {answer}")

        # Is u_text the original question?
        # Yes when nothing precedes it, or the preceding message is code.
        if i < 2:
            original_question = u_text
            break
        prev = history[i - 2]
        if prev.get("role") != "assistant" or prev.get("content", "").startswith("lua{"):
            original_question = u_text
            break

        # u_text is itself an answer to an earlier clarification — keep going
        answer = u_text
        i -= 2

    if not original_question:
        return False, prompt

    enriched = original_question + "\n" + "\n".join(qa_parts)
    return True, enriched


# Similarity threshold for RAG template substitution
RAG_SIMILARITY_THRESHOLD = 0.90

# Confidence threshold below which clarification is requested
CLARIFICATION_THRESHOLD = 0.5

# Max retry attempts for validator
MAX_RETRIES = 3

# Safety cap for debate rounds — critic decides dynamically whether to continue
MAX_DEBATE_ROUNDS_CAP = 5

# Max retries when Final Judge rejects the answer
MAX_JUDGE_RETRIES = 3


class PipelineEvent:
    """Event emitted by pipeline for WebSocket/TUI streaming."""
    def __init__(self, agent: str, status: str, data: dict | None = None):
        self.agent = agent
        self.status = status  # "active" | "done" | "skip"
        self.data = data or {}

    def to_dict(self) -> dict:
        return {"agent": self.agent, "status": self.status, **self.data}


async def run(
    prompt: str,
    context: Optional[dict] = None,
    history: Optional[list] = None,
    chat_mode: bool = False,
    event_cb: Optional[Callable] = None,
    stream_cb: Optional[Callable] = None,
) -> dict:
    """
    Main pipeline entry point.

    Args:
        prompt: Natural language request
        context: Optional explicit JSON context (wf.vars data)
        history: Conversation history for /chat
        chat_mode: Enable clarification questions
        event_cb: Async callable(PipelineEvent) for WebSocket/TUI
        stream_cb: Async callable(token: str) for code streaming

    Returns:
        Response dict with code, explanation, confidence, source, meta
    """
    original_prompt = prompt  # preserve before any enrichment
    state = {
        "prompt": prompt,
        "llm_calls": 0,
        "debate_rounds": 0,
        "retry_count": 0,
        "kb_stats": None,
        "runtime_output": None,
        "runtime_note": None,
    }

    async def emit(agent: str, status: str, **data):
        if event_cb:
            await event_cb(PipelineEvent(agent, status, data))

    # ─── Merge clarification context ─────────────────────────────────────────
    # When the user is replying to a clarification question, merge the
    # original request + all Q&A exchanges into a single enriched prompt
    # so downstream agents see the complete intent, not just "нужно".
    post_clarification, prompt = _merge_clarification_context(prompt, history)
    if post_clarification:
        log.info("pipeline", mode="post_clarification", prompt=prompt[:120])

    # ─── Error Correction (user reports runtime error / wrong output) ─────────
    # When the user says "не работает", "ошибка: X", etc. and there is
    # previous Lua code in history, route directly to refiner with the
    # error message — no need to go through the full generation pipeline.
    if not post_clarification:
        is_correction, error_ctx, prev_code = _detect_error_correction(prompt, history)
        if is_correction and prev_code:
            log.info("pipeline", mode="error_correction", error=error_ctx[:80])
            await emit("refiner", "active", reason="user_correction")
            corrected = await refiner.refine(
                prompt=original_prompt,
                code=prev_code,
                error=error_ctx,
                var_map={},
            )
            state["llm_calls"] += 1
            await emit("refiner", "done")

            if corrected.strip():
                explanation = await _explain(original_prompt, corrected, state)
                return formatter.build_response(
                    code=corrected,
                    explanation=explanation,
                    confidence=0.85,
                    source="user_corrected",
                    llm_calls=state["llm_calls"],
                    runtime_output=state.get("runtime_output"),
                    runtime_note=state.get("runtime_note"),
                )

    # ─── Code follow-up (modify / extend previous result) ────────────────────
    # When the user asks to modify, extend, or fix previously generated code,
    # inject the full previous code into the prompt so the generator can see it.
    code_followup = False
    followup_prev_code = ""
    if not post_clarification:
        code_followup, prompt, followup_prev_code = _detect_code_followup(prompt, history)
        if code_followup:
            log.info("pipeline", mode="code_followup", prompt=prompt[:120])

    state["prompt"] = prompt

    # ─── Conversational short-circuit ────────────────────────────────────────
    # If the user is asking about previous code/results rather than requesting
    # new code generation, answer conversationally without going through the
    # full Lua-generation pipeline.
    if _is_conversational(prompt, history):
        log.info("pipeline", mode="conversation", prompt=prompt[:80])
        answer = await _answer_conversation(prompt, history or [], state)
        return {
            "clarification": answer,
            "code": None,
            "source": "conversation",
            "confidence": 1.0,
            "meta": {"llm_calls": state["llm_calls"]},
        }

    # ─── Agent 0: Context Analyzer ───────────────────────────────────────────
    await emit("context_analyzer", "active")
    ctx_result = context_analyzer.analyze(prompt, context)
    var_map = ctx_result["var_map"]
    raw_context = ctx_result["raw_context"]
    await emit("context_analyzer", "done",
               has_context=ctx_result["has_context"],
               var_count=len(var_map))

    log.info("context_analyzer", has_context=ctx_result["has_context"], vars=list(var_map.keys()))

    # ─── Fast follow-up modification path ────────────────────────────────────
    # Updating an already generated script should be much cheaper than
    # regenerating everything from scratch. Try a direct code update first,
    # then fall back to the full pipeline only if the result looks unusable.
    if code_followup and followup_prev_code:
        await emit("refiner", "active", reason="followup")
        updated_code = await refiner.apply_followup(
            prompt=original_prompt,
            code=followup_prev_code,
            var_map=var_map,
        )
        state["llm_calls"] += 1
        await emit("refiner", "done", reason="followup")

        if updated_code.strip():
            updated_code = await _validate_and_retry(
                prompt=original_prompt,
                code=updated_code,
                var_map=var_map,
                raw_context=raw_context,
                state=state,
                event_cb=event_cb,
            )

            await emit("final_judge", "active", attempt=1)
            verdict = await final_judge.judge(original_prompt, updated_code)
            state["llm_calls"] += 1
            await emit("final_judge", "done",
                       accepted=verdict["accepted"],
                       comment=verdict["comment"])

            if verdict["accepted"]:
                return formatter.build_response(
                    code=updated_code,
                    explanation="Код обновлен с учетом follow-up запроса.",
                    confidence=0.9,
                    source="followup",
                    llm_calls=state["llm_calls"],
                    retry_count=state["retry_count"],
                    runtime_output=state.get("runtime_output"),
                    runtime_note=state.get("runtime_note"),
                )

            log.info("followup_modifier", rejected=True, comment=verdict["comment"])
        else:
            log.warning("followup_modifier", msg="empty result, falling back")

    # ─── Agent 0b: Schema Inferencer (if no context) ──────────────────────────
    inferred = False
    if not ctx_result["has_context"]:
        await emit("schema_inferencer", "active")
        schema = await schema_inferencer.infer(prompt)
        if schema["var_map"]:
            var_map = schema["var_map"]
            inferred = True
            await emit("schema_inferencer", "done",
                       confidence=schema["confidence"],
                       vars=list(var_map.keys()),
                       note=schema.get("note", ""))
            log.info("schema_inferencer", vars=list(var_map.keys()), confidence=schema["confidence"])
        else:
            await emit("schema_inferencer", "skip", reason="could not infer schema")
    else:
        await emit("schema_inferencer", "skip", reason="context provided")

    # ─── Agent 1: Intent Extractor ────────────────────────────────────────────
    await emit("intent_extractor", "active")
    intent = await intent_extractor.extract(prompt, ctx_result["has_context"])
    state["llm_calls"] += 1
    await emit("intent_extractor", "done",
               op_type=intent["op_type"],
               complexity=intent["complexity"],
               confidence=intent["confidence"])
    log.info("intent_extractor", **intent)

    # ─── Pattern Matcher ──────────────────────────────────────────────────────
    await emit("pattern_matcher", "active")
    pattern_result = match_pattern(prompt, var_map)

    # Enriched prompt for LLM generation if a fast-path result is rejected by judge
    _gen_prompt = prompt

    if pattern_result:
        await emit("pattern_matcher", "done",
                   hit=True,
                   pattern=pattern_result["pattern_name"],
                   confidence=1.0)
        log.info("pattern_matcher", hit=True, pattern=pattern_result["pattern_name"])
        code = pattern_result["code"]

        await emit("final_judge", "active", attempt=1)
        verdict = await final_judge.judge(prompt, code)
        state["llm_calls"] += 1

        if verdict["accepted"] or not code.strip():
            await emit("final_judge", "done", accepted=True, comment=verdict["comment"])
            explanation = await _explain(prompt, code, state)
            return formatter.build_response(
                code=code,
                explanation=explanation,
                confidence=1.0,
                source="pattern",
                pattern_name=pattern_result["pattern_name"],
                llm_calls=state["llm_calls"],
                runtime_output=state.get("runtime_output"),
                runtime_note=state.get("runtime_note"),
            )

        # Judge rejected — fall through to LLM generation with rejection context
        await emit("final_judge", "done", accepted=False, comment=verdict["comment"])
        log.info("final_judge", rejected=True, source="pattern",
                 attempt=1, comment=verdict["comment"])
        _gen_prompt = (
            f"{prompt}\n\n"
            f"[Pattern attempt was rejected: {verdict['comment']}]"
        )
    else:
        await emit("pattern_matcher", "skip", reason="no keyword match")
        log.info("pattern_matcher", hit=False)

    # ─── Agent 2: RAG Retriever ───────────────────────────────────────────────
    await emit("rag_retriever", "active")
    rag_results = rag_retriever.retrieve(prompt, n_results=2)
    top_result = rag_results[0] if rag_results else None
    similarity = top_result["similarity"] if top_result else 0.0

    await emit("rag_retriever", "done",
               top_similarity=similarity,
               count=len(rag_results))
    log.info("rag_retriever", similarity=similarity, count=len(rag_results))

    # ─── Template Match (RAG) ─────────────────────────────────────────────────
    if top_result and similarity >= RAG_SIMILARITY_THRESHOLD:
        await emit("template_match", "active", similarity=similarity)
        code = top_result["code"]
        await emit("template_match", "done", source="rag_template")
        log.info("template_match", hit=True, similarity=similarity)

        # ── Critic gate: check if the template actually fits the user's request ──
        await emit("critic", "active", round=1)
        fit = await critic.check_template_fit(prompt, code)
        state["llm_calls"] += 1

        if not fit["fits"]:
            await emit("critic", "done",
                       has_issues=True,
                       issues=[fit["reason"]],
                       severity="critical",
                       note="template rejected — does not match request")
            log.info("critic_template_gate", rejected=True, reason=fit["reason"])
            # Template doesn't match — fall through to LLM generation below
        else:
            await emit("critic", "done",
                       has_issues=False,
                       severity="none",
                       note=fit["reason"])
            log.info("critic_template_gate", rejected=False, reason=fit["reason"])

            await emit("final_judge", "active", attempt=1)
            verdict = await final_judge.judge(prompt, code)
            state["llm_calls"] += 1

            if verdict["accepted"] or not code.strip():
                await emit("final_judge", "done", accepted=True, comment=verdict["comment"])
                explanation = await _explain(prompt, code, state)
                return formatter.build_response(
                    code=code,
                    explanation=explanation,
                    confidence=similarity,
                    source="rag_template",
                    similarity=similarity,
                    llm_calls=state["llm_calls"],
                    runtime_output=state.get("runtime_output"),
                    runtime_note=state.get("runtime_note"),
                )

            # Judge rejected — fall through to LLM generation with rejection context
            await emit("final_judge", "done", accepted=False, comment=verdict["comment"])
            log.info("final_judge", rejected=True, source="rag_template",
                     attempt=1, comment=verdict["comment"])
            _gen_prompt = (
                f"{prompt}\n\n"
                f"[RAG template attempt was rejected: {verdict['comment']}]"
            )
        # (fall-through: template rejected by critic or judge, proceed to LLM generation)
    else:
        await emit("template_match", "skip", reason=f"similarity {similarity:.2f} < {RAG_SIMILARITY_THRESHOLD}")
        log.info("template_match", hit=False, similarity=similarity)

    # ─── Clarification (chat mode only) ───────────────────────────────────────
    # Skip clarification when the user is already replying to a previous one —
    # the prompt has been enriched with the full Q&A context above.
    if chat_mode and not post_clarification and not code_followup and clarification.needs_clarification(intent, var_map):
        await emit("clarification", "active")
        question = await clarification.clarify(prompt, intent, var_map)
        state["llm_calls"] += 1
        await emit("clarification", "done", question=question)
        log.info("clarification", question=question)
        return {
            "clarification": question,
            "code": None,
            "meta": {"llm_calls": state["llm_calls"]},
        }
    elif post_clarification:
        await emit("clarification", "skip", reason="post-clarification merge")

    # ─── Select generation path ───────────────────────────────────────────────
    complexity = intent.get("complexity", "simple")
    best_example = top_result  # Use best RAG result as few-shot example

    code = await _generate(
        prompt=_gen_prompt,
        var_map=var_map,
        complexity=complexity,
        example=best_example,
        state=state,
        event_cb=event_cb,
        stream_cb=stream_cb,
        history=history,
    )

    # ─── Critic Debate + Validation + Final Judge loop ────────────────────────
    judge_comment: str = ""
    for judge_attempt in range(MAX_JUDGE_RETRIES + 1):

        # Critic Debate (skip on subsequent judge retries if code was regenerated)
        code = await _debate(prompt, code, var_map, state, event_cb)

        # Validation + Retry Loop
        code = await _validate_and_retry(
            prompt=prompt,
            code=code,
            var_map=var_map,
            raw_context=raw_context,
            state=state,
            event_cb=event_cb,
        )

        # ── Final Judge ───────────────────────────────────────────────────────
        await _emit(event_cb, "final_judge", "active", attempt=judge_attempt + 1)
        verdict = await final_judge.judge(prompt, code)
        state["llm_calls"] += 1

        if verdict["accepted"] or not code.strip():
            await _emit(event_cb, "final_judge", "done",
                        accepted=True,
                        comment=verdict["comment"])
            break

        # Rejected — regenerate with judge's comment
        await _emit(event_cb, "final_judge", "done",
                    accepted=False,
                    comment=verdict["comment"])
        log.info("final_judge", rejected=True,
                 attempt=judge_attempt + 1,
                 comment=verdict["comment"])

        if judge_attempt < MAX_JUDGE_RETRIES:
            judge_comment = verdict["comment"]
            enriched_prompt = (
                f"{prompt}\n\n"
                f"[Previous attempt was rejected: {judge_comment}]"
            )
            await _emit(event_cb, "code_generator", "active", mode="judge_regen")
            code = await code_generator.generate_simple(
                prompt=enriched_prompt,
                var_map=var_map,
                example=best_example,
            )
            state["llm_calls"] += 1
            await _emit(event_cb, "code_generator", "done", mode="judge_regenerated")

    # ─── Self-Learning ────────────────────────────────────────────────────────
    # Add successful generation to ChromaDB so similar future requests
    # get a RAG template hit instead of going through the full LLM pipeline.
    if code and code.strip():
        if self_learner.is_enabled():
            await emit("self_learner", "active")
            learn_result = await self_learner.learn(
                prompt=prompt,
                code=code,
                source="generated" if not inferred else "generated+inferred",
            )
            await emit("self_learner", "done",
                       learned=learn_result.get("learned", False),
                       kb_total=learn_result.get("kb_stats", {}).get("total", 0))
            log.info("self_learner", **learn_result)
        else:
            await emit("self_learner", "skip", reason="auto-learning disabled")

    # ─── Explainability ───────────────────────────────────────────────────────
    explanation = await _explain(prompt, code, state)

    # ─── Format and return ────────────────────────────────────────────────────
    if event_cb:
        await event_cb(PipelineEvent("formatter", "done"))

    return formatter.build_response(
        code=code,
        explanation=explanation,
        confidence=intent.get("confidence", 0.7),
        source="generated" if not inferred else "generated+inferred",
        similarity=similarity,
        llm_calls=state["llm_calls"],
        debate_rounds=state["debate_rounds"],
        retry_count=state["retry_count"],
        runtime_output=state.get("runtime_output"),
        runtime_note=state.get("runtime_note"),
    )


async def _generate(
    prompt: str,
    var_map: dict,
    complexity: str,
    example: dict | None,
    state: dict,
    event_cb,
    stream_cb,
    history: Optional[list] = None,
) -> str:
    """Route to simple or chunked generation."""
    if complexity == "complex":
        # Plan first
        await _emit(event_cb, "planner", "active")
        plan = await planner.plan(prompt, var_map)
        state["llm_calls"] += 1
        await _emit(event_cb, "planner", "done", plan=plan)
        log.info("planner", plan=plan)

        await _emit(event_cb, "code_generator", "active", mode="chunked", chunks=len(plan))
        code, llm_calls_used = await code_generator.generate_chunked(
            prompt=prompt,
            var_map=var_map,
            plan=plan,
            example=example,
            stream_cb=stream_cb,
            history=history,
        )
        state["llm_calls"] += llm_calls_used
    else:
        await _emit(event_cb, "code_generator", "active", mode="simple")
        code = await code_generator.generate_simple(
            prompt=prompt,
            var_map=var_map,
            example=example,
            stream_cb=stream_cb,
            history=history,
        )
        state["llm_calls"] += 1

    await _emit(event_cb, "code_generator", "done", lines=len(code.split("\n")))
    log.info("code_generator", lines=len(code.split("\n")))
    return code


async def _debate(prompt: str, code: str, var_map: dict, state: dict, event_cb) -> str:
    """Run Generator↔Critic debate loop.

    The critic decides dynamically whether another round is needed via
    ``needs_another_round``. A hard cap (MAX_DEBATE_ROUNDS_CAP) prevents
    infinite loops.
    """
    for round_num in range(MAX_DEBATE_ROUNDS_CAP):
        await _emit(event_cb, "critic", "active", round=round_num + 1)
        review = await critic.review(prompt, code, var_map)
        state["llm_calls"] += 1
        state["debate_rounds"] += 1

        if review["has_issues"] and review["severity"] == "critical":
            await _emit(event_cb, "critic", "done",
                        has_issues=True,
                        issues=review["issues"],
                        severity=review["severity"],
                        round=round_num + 1,
                        needs_another_round=review.get("needs_another_round", False))
            log.info("critic", has_issues=True, issues=review["issues"],
                     needs_another_round=review.get("needs_another_round"))

            await _emit(event_cb, "code_generator", "active", mode="revision")
            revised = await critic.fix_with_critique(prompt, code, review["issues"], var_map)
            state["llm_calls"] += 1
            if revised.strip():
                code = revised
            else:
                log.warning("critic_debate", msg="fix_with_critique returned empty code, keeping previous")
            await _emit(event_cb, "code_generator", "done", mode="revised")

            # Stop if critic says no more rounds needed
            if not review.get("needs_another_round", False):
                log.info("critic_debate", msg="critic approved after fix, stopping")
                break
        else:
            await _emit(event_cb, "critic", "done",
                        has_issues=review["has_issues"],
                        severity=review["severity"],
                        round=round_num + 1)
            log.info("critic", has_issues=False, rounds_used=round_num + 1)
            break

    return code


async def _validate_and_retry(
    prompt: str,
    code: str,
    var_map: dict,
    raw_context: dict | None,
    state: dict,
    event_cb,
) -> str:
    """Syntax + runtime validation with retry loop."""
    for attempt in range(MAX_RETRIES + 1):
        # Syntax validation
        await _emit(event_cb, "syntax_validator", "active", attempt=attempt)
        is_valid, error = syntax_validator.validate(code)
        await _emit(event_cb, "syntax_validator", "done", valid=is_valid, error=error)
        log.info("syntax_validator", valid=is_valid, error=error or None)

        if not is_valid:
            if attempt < MAX_RETRIES:
                state["retry_count"] += 1
                if not code.strip():
                    # Empty code — refiner is useless, regenerate from scratch
                    await _emit(event_cb, "code_generator", "active", mode="regen")
                    code = await code_generator.generate_simple(prompt, var_map)
                    state["llm_calls"] += 1
                    await _emit(event_cb, "code_generator", "done", mode="regenerated")
                else:
                    await _emit(event_cb, "refiner", "active", reason="syntax_error")
                    code = await refiner.refine(prompt, code, error, var_map)
                    state["llm_calls"] += 1
                    await _emit(event_cb, "refiner", "done")
                continue
            else:
                break

        # Runtime test — skip when no real context was provided.
        # Without actual wf.vars data the harness stub is empty and the
        # generated code will always fail on variable access (nil index).
        if raw_context is None:
            state["runtime_note"] = "no_context"
            state["runtime_output"] = None
            await _emit(event_cb, "runtime_tester", "skip",
                        reason="no context — cannot build meaningful stub")
            log.info("runtime_tester", skipped=True, reason="no real context")
            break

        state["runtime_note"] = None
        await _emit(event_cb, "runtime_tester", "active")
        passed, output = runtime_tester.test(code, raw_context)
        state["runtime_output"] = output
        await _emit(event_cb, "runtime_tester", "done", passed=passed, output=output[:100] if output else "")
        log.info("runtime_tester", passed=passed, output=output[:50] if output else None)

        if not passed:
            if attempt < MAX_RETRIES:
                state["retry_count"] += 1
                await _emit(event_cb, "refiner", "active", reason="runtime_error")
                code = await refiner.refine(prompt, code, output, var_map)
                state["llm_calls"] += 1
                await _emit(event_cb, "refiner", "done")
                continue
            else:
                break
        else:
            break

    return code


async def _explain(prompt: str, code: str, state: dict) -> str:
    """Get explanation for the code."""
    try:
        explanation = await explainability.explain(prompt, code)
        state["llm_calls"] += 1
        return explanation
    except Exception:
        return ""


async def _emit(event_cb, agent: str, status: str, **data):
    if event_cb:
        await event_cb(PipelineEvent(agent, status, data))


_CONVERSATION_SYSTEM = """Ты — помощник по Lua-коду для платформы LowCode (MWS Octapi).
Отвечай кратко и по-русски. Если просят объяснить код — объясни каждую строку простым языком.
Не генерируй новый код — только отвечай на вопрос пользователя на основе диалога выше."""


async def _answer_conversation(prompt: str, history: list, state: dict) -> str:
    """Generate a conversational answer using history context (no code generation)."""
    # Build compact history — last 6 messages (3 exchanges)
    lines = []
    for msg in history[-6:]:
        role = "Пользователь" if msg["role"] == "user" else "Ассистент"
        content = msg["content"]
        if isinstance(content, str) and content.startswith("lua{") and content.endswith("}lua"):
            content = "```lua\n" + content[4:-4].strip() + "\n```"
        lines.append(f"{role}: {content}")

    history_text = "\n".join(lines) if lines else "(история пуста)"
    user_msg = f"История диалога:\n{history_text}\n\nВопрос: {prompt}"

    try:
        answer = await ollama_client.generate(
            system=_CONVERSATION_SYSTEM,
            user=user_msg,
            temperature=0.3,
            max_tokens=256,
            think=False,
        )
        state["llm_calls"] += 1
        return answer or "Не могу ответить на этот вопрос."
    except Exception as e:
        log.warning("conversation_error", error=str(e))
        return "Не удалось сформировать ответ."
