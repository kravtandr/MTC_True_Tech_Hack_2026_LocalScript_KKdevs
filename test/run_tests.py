#!/usr/bin/env python3
"""
Test runner for LocalScript.

Supports:
- single-shot generation tests against `/generate`
- multi-turn dialogue tests against `/chat`, where GPT-5.4 simulates the user
  and also evaluates whether the final answer and iterations were correct
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dialog_cases import DIALOG_CASES, DialogueCase
from evaluator import (
    DialogueEvaluationResult,
    EvaluationResult,
    Evaluator,
)
from test_cases import TEST_CASES, TestCase

DEFAULT_BASE_URL = "http://localhost:8080"
# Allow long multi-turn generations and follow-up refinements to finish.
REQUEST_TIMEOUT = 600.0


def call_generate(base_url: str, prompt: str, context: dict | None) -> dict:
    """Call POST /generate and return the response dict."""
    payload: dict[str, Any] = {"prompt": prompt}
    if context is not None:
        payload["context"] = context

    resp = httpx.post(
        f"{base_url}/generate",
        json=payload,
        timeout=REQUEST_TIMEOUT,
    )
    resp.raise_for_status()
    return resp.json()


def call_chat(
    base_url: str,
    prompt: str,
    *,
    context: dict | None = None,
    history: Optional[list[dict[str, str]]] = None,
    session_id: Optional[str] = None,
) -> dict:
    """Call POST /chat and return the response dict."""
    payload: dict[str, Any] = {"prompt": prompt}
    if context is not None:
        payload["context"] = context
    if history:
        payload["history"] = history
    if session_id:
        payload["session_id"] = session_id

    resp = httpx.post(
        f"{base_url}/chat",
        json=payload,
        timeout=REQUEST_TIMEOUT,
    )
    resp.raise_for_status()
    return resp.json()


def run_single_attempt(
    case: TestCase,
    base_url: str,
    evaluator: Evaluator | None,
    run_idx: int,
    total_runs: int,
) -> dict:
    """Run one single-shot `/generate` attempt."""
    prefix = f"  [{case.id} r{run_idx}/{total_runs}]"
    result: dict[str, Any] = {
        "run": run_idx,
        "generated_code": "",
        "status": "unknown",
        "api_error": None,
        "api_response_time": 0.0,
        "api_source": "",
        "api_confidence": 0.0,
        "evaluation": None,
    }

    print(f"{prefix} Запрос...", end=" ", flush=True)
    t0 = time.time()

    try:
        api_response = call_generate(base_url, case.prompt, case.context)
        elapsed = time.time() - t0
        generated = api_response.get("code", "")
        result["generated_code"] = generated
        result["api_response_time"] = round(elapsed, 2)
        result["api_source"] = api_response.get("source", "")
        result["api_confidence"] = api_response.get("confidence", 0.0)
        print(f"OK ({elapsed:.1f}s, src={api_response.get('source', '?')})", end="", flush=True)
    except Exception as e:
        elapsed = time.time() - t0
        result["api_error"] = str(e)
        result["api_response_time"] = round(elapsed, 2)
        result["status"] = "api_error"
        print(f"ОШИБКА API: {e}")
        return result

    if evaluator is None:
        result["status"] = "skipped_eval"
        print(" (оценка пропущена)")
        return result

    print(" → оценка...", end=" ", flush=True)

    eval_result: EvaluationResult = evaluator.evaluate(
        prompt=case.prompt,
        context=case.context,
        generated_code=generated,
        reference_code=case.expected_code,
        task_description=case.description,
    )

    result["evaluation"] = {
        "valid": eval_result.valid,
        "score": eval_result.score,
        "comment": eval_result.comment,
        "error": eval_result.error,
    }

    if eval_result.error:
        result["status"] = "eval_error"
        print(f"ОШИБКА: {eval_result.error}")
    elif eval_result.valid:
        result["status"] = "pass"
        print(f"PASS {eval_result.score}/10")
    else:
        result["status"] = "fail"
        print(f"FAIL {eval_result.score}/10")

    return result


def run_dialog_attempt(
    case: DialogueCase,
    base_url: str,
    evaluator: Evaluator,
    run_idx: int,
    total_runs: int,
) -> dict:
    """Run one multi-turn `/chat` dialogue attempt."""
    prefix = f"  [{case.id} r{run_idx}/{total_runs}]"
    result: dict[str, Any] = {
        "run": run_idx,
        "status": "unknown",
        "api_error": None,
        "total_api_time": 0.0,
        "simulation_warnings": [],
        "heuristics": {},
        "transcript": [],
        "evaluation": None,
        "final_code": "",
    }

    session_id = f"dlg-{case.id}-{run_idx}-{int(time.time() * 1000)}"
    history: list[dict[str, str]] = []
    total_elapsed = 0.0

    print(f"{prefix} Диалог...", end=" ", flush=True)

    for stage_idx, stage in enumerate(case.stages, 1):
        simulated = evaluator.simulate_user_turn(
            case_name=case.name,
            case_description=case.description,
            stage_name=stage.name,
            stage_instruction=stage.user_goal,
            transcript=result["transcript"],
            fallback_message=stage.fallback_user_message,
            expected_assistant=stage.expected_assistant,
        )

        if simulated.used_fallback:
            result["simulation_warnings"].append({
                "stage_id": stage.id,
                "error": simulated.error,
            })

        t0 = time.time()
        try:
            api_response = call_chat(
                base_url,
                simulated.message,
                context=stage.context,
                history=history,
                session_id=session_id,
            )
        except Exception as e:
            elapsed = time.time() - t0
            total_elapsed += elapsed
            result["api_error"] = f"stage={stage.id}: {e}"
            result["total_api_time"] = round(total_elapsed, 2)
            result["status"] = "api_error"
            print(f"ОШИБКА API на этапе {stage_idx}: {e}")
            return result

        elapsed = time.time() - t0
        total_elapsed += elapsed

        assistant_kind = detect_assistant_kind(api_response)
        assistant_content = extract_assistant_content(api_response)
        turn = {
            "stage_id": stage.id,
            "stage_name": stage.name,
            "expected_assistant": stage.expected_assistant,
            "user_message": simulated.message,
            "context": stage.context,
            "assistant_kind": assistant_kind,
            "assistant_content": assistant_content,
            "assistant_source": api_response.get("source", ""),
            "assistant_confidence": api_response.get("confidence", 0.0),
            "assistant_meta": api_response.get("meta", {}),
            "response_time": round(elapsed, 2),
            "used_fallback_user": simulated.used_fallback,
            "simulation_error": simulated.error,
        }
        result["transcript"].append(turn)

        history.append({"role": "user", "content": simulated.message})
        history.append({"role": "assistant", "content": assistant_content})

    result["total_api_time"] = round(total_elapsed, 2)
    result["heuristics"] = compute_dialog_heuristics(case, result["transcript"])
    result["final_code"] = extract_last_code(result["transcript"])

    print(f"OK ({len(result['transcript'])} ходов, {total_elapsed:.1f}s)", end="", flush=True)
    print(" → оценка...", end=" ", flush=True)

    eval_result: DialogueEvaluationResult = evaluator.evaluate_dialogue(
        case_name=case.name,
        case_description=case.description,
        final_task_description=case.final_task_description,
        final_expected_code=case.final_expected_code,
        transcript=result["transcript"],
        require_clarification=case.require_clarification,
        require_followup=case.require_followup,
        heuristic_checks=result["heuristics"],
    )

    result["evaluation"] = {
        "valid": eval_result.valid,
        "score": eval_result.score,
        "comment": eval_result.comment,
        "checks": eval_result.checks,
        "error": eval_result.error,
    }

    if eval_result.error:
        result["status"] = "eval_error"
        print(f"ОШИБКА: {eval_result.error}")
    elif eval_result.valid:
        result["status"] = "pass"
        print(f"PASS {eval_result.score}/10")
    else:
        result["status"] = "fail"
        print(f"FAIL {eval_result.score}/10")

    return result


def detect_assistant_kind(response: dict) -> str:
    """Classify `/chat` response into clarification/code/conversation/other."""
    clarification = response.get("clarification")
    code = response.get("code")
    source = response.get("source", "")

    if clarification:
        return "conversation" if source == "conversation" else "clarification"
    if code:
        return "code"
    return "other"


def extract_assistant_content(response: dict) -> str:
    """Return assistant content in the same shape expected by `/chat` history."""
    if response.get("code"):
        return str(response["code"])
    if response.get("clarification"):
        return str(response["clarification"])
    if response.get("explanation"):
        return str(response["explanation"])
    return ""


def extract_last_code(transcript: list[dict[str, Any]]) -> str:
    """Get the last assistant code message from a transcript."""
    for turn in reversed(transcript):
        if turn.get("assistant_kind") == "code":
            return turn.get("assistant_content", "")
    return ""


def compute_dialog_heuristics(case: DialogueCase, transcript: list[dict[str, Any]]) -> dict[str, bool]:
    """Lightweight runner-side checks passed to the GPT evaluator."""
    assistant_kinds = [turn.get("assistant_kind", "other") for turn in transcript]
    code_turns = [turn for turn in transcript if turn.get("assistant_kind") == "code"]
    stage_expectations_met = all(
        stage_ok(turn.get("expected_assistant", "any"), turn.get("assistant_kind", "other"))
        for turn in transcript
    )

    changed_after_followup = False
    if len(code_turns) >= 2:
        changed_after_followup = code_turns[-1].get("assistant_content", "") != code_turns[-2].get("assistant_content", "")

    return {
        "clarification_seen": "clarification" in assistant_kinds,
        "conversation_seen": "conversation" in assistant_kinds,
        "multiple_code_answers": len(code_turns) >= 2,
        "final_answer_is_code": bool(code_turns),
        "followup_changed_output": changed_after_followup,
        "all_stage_expectations_met": stage_expectations_met,
        "required_clarification_satisfied": (not case.require_clarification) or ("clarification" in assistant_kinds),
        "required_followup_satisfied": (not case.require_followup) or (len(code_turns) >= 2 and changed_after_followup),
    }


def stage_ok(expected: str, actual: str) -> bool:
    """Whether an observed assistant response matches the stage expectation."""
    if expected == "any":
        return True
    return expected == actual


def aggregate_generation_runs(case: TestCase, attempts: list[dict]) -> dict:
    """Aggregate multiple single-shot attempts."""
    scores = [
        attempt["evaluation"]["score"]
        for attempt in attempts
        if attempt.get("evaluation") and attempt["evaluation"].get("score") is not None
    ]
    pass_count = sum(1 for attempt in attempts if attempt["status"] == "pass")
    fail_count = sum(1 for attempt in attempts if attempt["status"] == "fail")
    error_count = sum(1 for attempt in attempts if attempt["status"] in ("api_error", "eval_error"))
    total = len(attempts)

    avg_score = sum(scores) / len(scores) if scores else 0.0
    best_score = max(scores) if scores else 0
    worst_score = min(scores) if scores else 0

    if pass_count == total:
        agg_status = "pass"
    elif pass_count == 0:
        agg_status = "fail"
    else:
        agg_status = "flaky"

    best_attempt = max(attempts, key=lambda a: (a.get("evaluation") or {}).get("score", -1))

    return {
        "id": case.id,
        "name": case.name,
        "prompt": case.prompt,
        "reference_code": case.expected_code,
        "status": agg_status,
        "runs": total,
        "pass_count": pass_count,
        "fail_count": fail_count,
        "error_count": error_count,
        "avg_score": round(avg_score, 1),
        "best_score": best_score,
        "worst_score": worst_score,
        "best_generated_code": best_attempt.get("generated_code", ""),
        "best_comment": (best_attempt.get("evaluation") or {}).get("comment", ""),
        "attempts": attempts,
    }


def aggregate_dialog_runs(case: DialogueCase, attempts: list[dict]) -> dict:
    """Aggregate multiple dialogue attempts."""
    scores = [
        attempt["evaluation"]["score"]
        for attempt in attempts
        if attempt.get("evaluation") and attempt["evaluation"].get("score") is not None
    ]
    pass_count = sum(1 for attempt in attempts if attempt["status"] == "pass")
    fail_count = sum(1 for attempt in attempts if attempt["status"] == "fail")
    error_count = sum(1 for attempt in attempts if attempt["status"] in ("api_error", "eval_error"))
    total = len(attempts)

    avg_score = sum(scores) / len(scores) if scores else 0.0
    best_score = max(scores) if scores else 0
    worst_score = min(scores) if scores else 0

    if pass_count == total:
        agg_status = "pass"
    elif pass_count == 0:
        agg_status = "fail"
    else:
        agg_status = "flaky"

    best_attempt = max(attempts, key=lambda a: (a.get("evaluation") or {}).get("score", -1))
    best_eval = best_attempt.get("evaluation") or {}

    return {
        "id": case.id,
        "name": case.name,
        "description": case.description,
        "status": agg_status,
        "runs": total,
        "pass_count": pass_count,
        "fail_count": fail_count,
        "error_count": error_count,
        "avg_score": round(avg_score, 1),
        "best_score": best_score,
        "worst_score": worst_score,
        "best_comment": best_eval.get("comment", ""),
        "best_checks": best_eval.get("checks", {}),
        "best_final_code": best_attempt.get("final_code", ""),
        "attempts": attempts,
    }


def print_generation_summary(results: list[dict], total_runs: int) -> None:
    """Print a summary table for single-shot generation tests."""
    total = len(results)
    passed = sum(1 for result in results if result["status"] == "pass")
    failed = sum(1 for result in results if result["status"] == "fail")
    flaky = sum(1 for result in results if result["status"] == "flaky")
    errors = sum(1 for result in results if result["status"] in ("api_error", "eval_error"))

    avg_scores = [result["avg_score"] for result in results if result["avg_score"] > 0]
    overall_avg = sum(avg_scores) / len(avg_scores) if avg_scores else 0.0

    print("\n" + "=" * 80)
    print(f"ИТОГИ SINGLE-SHOT ТЕСТИРОВАНИЯ ({total_runs} прогон(ов) на кейс)")
    print("=" * 80)
    runs_hdr = "" if total_runs == 1 else "Pass/Fail  "
    print(f"{'ID':<20} {'Статус':<12} {runs_hdr}{'Ср.балл':<10} {'Мин-Макс':<10} {'Комментарий'}")
    print("-" * 80)

    for result in results:
        status = result["status"].upper()
        runs_str = f"{result['pass_count']}/{result['fail_count']}      " if total_runs > 1 else ""
        avg_str = f"{result['avg_score']}/10"
        range_str = f"{result['worst_score']}-{result['best_score']}" if total_runs > 1 else f"{result['best_score']}/10"
        comment = result.get("best_comment", "")
        max_comment = 30 if total_runs > 1 else 40
        if len(comment) > max_comment:
            comment = comment[:max_comment - 3] + "..."
        print(f"{result['id']:<20} {status:<12} {runs_str}{avg_str:<10} {range_str:<10} {comment}")

    print("-" * 80)
    parts = [f"Всего: {total}", f"Стабильно пройдено: {passed}"]
    if flaky:
        parts.append(f"Нестабильно: {flaky}")
    parts.append(f"Провалено: {failed}")
    if errors:
        parts.append(f"Ошибки: {errors}")
    print(" | ".join(parts))
    print(f"Средний балл: {overall_avg:.1f}/10")
    print("=" * 80)


def print_dialog_summary(results: list[dict], total_runs: int) -> None:
    """Print a summary table for multi-turn dialogue tests."""
    total = len(results)
    passed = sum(1 for result in results if result["status"] == "pass")
    failed = sum(1 for result in results if result["status"] == "fail")
    flaky = sum(1 for result in results if result["status"] == "flaky")
    errors = sum(1 for result in results if result["status"] in ("api_error", "eval_error"))

    avg_scores = [result["avg_score"] for result in results if result["avg_score"] > 0]
    overall_avg = sum(avg_scores) / len(avg_scores) if avg_scores else 0.0

    print("\n" + "=" * 100)
    print(f"ИТОГИ DIALOG ТЕСТИРОВАНИЯ ({total_runs} прогон(ов) на кейс)")
    print("=" * 100)
    runs_hdr = "" if total_runs == 1 else "Pass/Fail  "
    print(f"{'ID':<30} {'Статус':<12} {runs_hdr}{'Ср.балл':<10} {'Checks':<18} {'Комментарий'}")
    print("-" * 100)

    for result in results:
        status = result["status"].upper()
        runs_str = f"{result['pass_count']}/{result['fail_count']}      " if total_runs > 1 else ""
        avg_str = f"{result['avg_score']}/10"
        checks = result.get("best_checks", {})
        checks_str = (
            f"C={'Y' if checks.get('clarification_used') else 'N'} "
            f"F={'Y' if checks.get('followup_handled') else 'N'} "
            f"A={'Y' if checks.get('final_answer_correct') else 'N'}"
        )
        comment = result.get("best_comment", "")
        if len(comment) > 36:
            comment = comment[:33] + "..."
        print(f"{result['id']:<30} {status:<12} {runs_str}{avg_str:<10} {checks_str:<18} {comment}")

    print("-" * 100)
    parts = [f"Всего: {total}", f"Стабильно пройдено: {passed}"]
    if flaky:
        parts.append(f"Нестабильно: {flaky}")
    parts.append(f"Провалено: {failed}")
    if errors:
        parts.append(f"Ошибки: {errors}")
    print(" | ".join(parts))
    print(f"Средний балл: {overall_avg:.1f}/10")
    print("=" * 100)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Тестирование LocalScript: single-shot прогон через /generate и "
            "multi-turn dialog прогон через /chat с GPT-5.4 как user simulator/judge"
        ),
    )
    parser.add_argument(
        "--base-url",
        default=os.environ.get("BASE_URL", DEFAULT_BASE_URL),
        help=f"URL API LocalScript (default: {DEFAULT_BASE_URL})",
    )
    parser.add_argument(
        "--openai-key",
        default=os.environ.get("OPENAI_API_KEY"),
        help="OpenAI API key (или env OPENAI_API_KEY)",
    )
    parser.add_argument(
        "--model",
        default="gpt-5.4",
        help="Модель OpenAI для оценки и user simulation (default: gpt-5.4)",
    )
    parser.add_argument(
        "--output",
        default="test/results.json",
        help="Путь для сохранения результатов в JSON (default: test/results.json)",
    )
    parser.add_argument(
        "--mode",
        choices=("generate", "dialog", "all"),
        default="generate",
        help="Что запускать: generate | dialog | all (default: generate)",
    )
    parser.add_argument(
        "--case",
        nargs="*",
        help="ID generate-кейсов для запуска (по умолчанию — все)",
    )
    parser.add_argument(
        "--dialog-case",
        nargs="*",
        help="ID dialog-кейсов для запуска (по умолчанию — все)",
    )
    parser.add_argument(
        "--runs",
        type=int,
        default=1,
        help="Количество прогонов каждого кейса (default: 1)",
    )
    parser.add_argument(
        "--skip-eval",
        action="store_true",
        help="Пропустить оценку через OpenAI. Для dialog-режима недоступно.",
    )
    return parser.parse_args()


def select_generate_cases(selected_ids: Optional[list[str]]) -> list[TestCase]:
    if not selected_ids:
        return TEST_CASES

    cases = [case for case in TEST_CASES if case.id in selected_ids]
    unknown = set(selected_ids) - {case.id for case in cases}
    if unknown:
        print(f"Неизвестные generate-кейсы: {sorted(unknown)}")
        print(f"Доступные: {[case.id for case in TEST_CASES]}")
        sys.exit(1)
    return cases


def select_dialog_cases(selected_ids: Optional[list[str]]) -> list[DialogueCase]:
    if not selected_ids:
        return DIALOG_CASES

    cases = [case for case in DIALOG_CASES if case.id in selected_ids]
    unknown = set(selected_ids) - {case.id for case in cases}
    if unknown:
        print(f"Неизвестные dialog-кейсы: {sorted(unknown)}")
        print(f"Доступные: {[case.id for case in DIALOG_CASES]}")
        sys.exit(1)
    return cases


def health_check(base_url: str) -> None:
    print(f"Проверка доступности API: {base_url}")
    try:
        health = httpx.get(f"{base_url}/health", timeout=10.0)
        health.raise_for_status()
        health_data = health.json()
        print(f"  Статус: {health_data.get('status', '?')}")
        ollama = health_data.get("ollama", {})
        print(f"  Ollama: {ollama.get('status', '?')} (модель: {ollama.get('model', '?')})")
        settings = health_data.get("settings", {})
        if settings:
            print(
                "  Settings:"
                f" auto_learn={settings.get('auto_learn')}"
                f", reset_learned_on_start={settings.get('reset_learned_on_start')}"
            )
    except Exception as e:
        print(f"  ОШИБКА: не удалось подключиться к API — {e}")
        sys.exit(1)


def main() -> None:
    args = parse_args()
    total_runs = max(1, args.runs)

    run_generate = args.mode in {"generate", "all"}
    run_dialog = args.mode in {"dialog", "all"}

    generate_cases = select_generate_cases(args.case) if run_generate else []
    dialog_cases = select_dialog_cases(args.dialog_case) if run_dialog else []

    health_check(args.base_url)

    evaluator: Evaluator | None = None
    if not args.skip_eval and args.openai_key:
        evaluator = Evaluator(api_key=args.openai_key, model=args.model)
        print(f"\nOpenAI-модель для judge/user simulation: {args.model}")
    elif args.skip_eval:
        print("\nОценка через OpenAI отключена флагом --skip-eval")
    else:
        print("\nВНИМАНИЕ: OpenAI ключ не задан.")

    if run_dialog and (args.skip_eval or evaluator is None):
        print("\nОШИБКА: dialog-режим требует OpenAI ключ и включенную оценку.")
        print("  Уберите --skip-eval и передайте --openai-key или env OPENAI_API_KEY.")
        sys.exit(1)

    generation_results: list[dict] = []
    dialog_results: list[dict] = []

    if run_generate:
        total_attempts = len(generate_cases) * total_runs
        print(f"\nЗапуск single-shot тестов: {len(generate_cases)} кейсов x {total_runs} = {total_attempts} запросов\n")
        for idx, case in enumerate(generate_cases, 1):
            print(f"[GEN {idx}/{len(generate_cases)}] {case.name}")
            attempts = []
            for run_idx in range(1, total_runs + 1):
                attempts.append(run_single_attempt(case, args.base_url, evaluator, run_idx, total_runs))
            agg = aggregate_generation_runs(case, attempts)
            generation_results.append(agg)
            if total_runs > 1:
                print(f"  → {agg['status'].upper()} (avg={agg['avg_score']}/10, {agg['pass_count']}/{total_runs} passed)")
            print()

        print_generation_summary(generation_results, total_runs)

    if run_dialog:
        total_attempts = len(dialog_cases) * total_runs
        print(f"\nЗапуск dialog тестов: {len(dialog_cases)} кейсов x {total_runs} = {total_attempts} диалогов\n")
        for idx, case in enumerate(dialog_cases, 1):
            print(f"[DIALOG {idx}/{len(dialog_cases)}] {case.name}")
            attempts = []
            for run_idx in range(1, total_runs + 1):
                attempts.append(run_dialog_attempt(case, args.base_url, evaluator, run_idx, total_runs))
            agg = aggregate_dialog_runs(case, attempts)
            dialog_results.append(agg)
            if total_runs > 1:
                print(f"  → {agg['status'].upper()} (avg={agg['avg_score']}/10, {agg['pass_count']}/{total_runs} passed)")
            print()

        print_dialog_summary(dialog_results, total_runs)

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    report = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "base_url": args.base_url,
        "eval_model": args.model if evaluator else None,
        "mode": args.mode,
        "runs_per_case": total_runs,
        "total_generate_cases": len(generate_cases),
        "total_dialog_cases": len(dialog_cases),
        "generate_passed": sum(1 for result in generation_results if result["status"] == "pass"),
        "generate_flaky": sum(1 for result in generation_results if result["status"] == "flaky"),
        "generate_failed": sum(1 for result in generation_results if result["status"] == "fail"),
        "dialog_passed": sum(1 for result in dialog_results if result["status"] == "pass"),
        "dialog_flaky": sum(1 for result in dialog_results if result["status"] == "flaky"),
        "dialog_failed": sum(1 for result in dialog_results if result["status"] == "fail"),
        "results": generation_results,
        "dialog_results": dialog_results,
    }

    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\nДетальные результаты сохранены: {output_path}")


if __name__ == "__main__":
    main()
