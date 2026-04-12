#!/usr/bin/env python3
"""
Test runner for LocalScript Lua code generation.

Runs each test case against the /generate API multiple times (--runs),
then uses OpenAI GPT-5.4 to evaluate. Multiple runs help distinguish
persistent failures from random LLM variance.

Usage:
    python test/run_tests.py [--base-url URL] [--openai-key KEY] [--runs N]
    python test/run_tests.py --help

Environment variables:
    OPENAI_API_KEY   -- OpenAI API key (alternative to --openai-key)
    BASE_URL         -- API base URL (alternative to --base-url)
"""

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent))
from evaluator import Evaluator, EvaluationResult
from test_cases import TEST_CASES, TestCase

DEFAULT_BASE_URL = "http://localhost:8080"
REQUEST_TIMEOUT = 120.0


def call_generate(base_url: str, prompt: str, context: dict | None) -> dict:
    """Call POST /generate and return the response dict."""
    payload: dict = {"prompt": prompt}
    if context is not None:
        payload["context"] = context

    resp = httpx.post(
        f"{base_url}/generate",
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
    """Run one attempt of a test case: call API then evaluate."""
    prefix = f"  [{case.id} r{run_idx}/{total_runs}]"
    result: dict = {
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


def aggregate_runs(case: TestCase, attempts: list[dict]) -> dict:
    """Aggregate multiple run results into a single case result."""
    scores = [
        a["evaluation"]["score"]
        for a in attempts
        if a.get("evaluation") and a["evaluation"].get("score") is not None
    ]
    pass_count = sum(1 for a in attempts if a["status"] == "pass")
    fail_count = sum(1 for a in attempts if a["status"] == "fail")
    error_count = sum(1 for a in attempts if a["status"] in ("api_error", "eval_error"))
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


def print_summary(results: list[dict], total_runs: int) -> None:
    """Print a summary table of all aggregated test results."""
    total = len(results)
    passed = sum(1 for r in results if r["status"] == "pass")
    failed = sum(1 for r in results if r["status"] == "fail")
    flaky = sum(1 for r in results if r["status"] == "flaky")
    errors = sum(1 for r in results if r["status"] in ("api_error", "eval_error"))

    avg_scores = [r["avg_score"] for r in results if r["avg_score"] > 0]
    overall_avg = sum(avg_scores) / len(avg_scores) if avg_scores else 0.0

    print("\n" + "=" * 80)
    print(f"ИТОГИ ТЕСТИРОВАНИЯ ({total_runs} прогон(ов) на кейс)")
    print("=" * 80)

    status_hdr = "Статус" if total_runs == 1 else "Статус"
    runs_hdr = "" if total_runs == 1 else "Pass/Fail  "
    print(f"{'ID':<20} {status_hdr:<12} {runs_hdr}{'Ср.балл':<10} {'Мин-Макс':<10} {'Комментарий'}")
    print("-" * 80)

    for r in results:
        status = r["status"].upper()
        if total_runs > 1:
            runs_str = f"{r['pass_count']}/{r['fail_count']}      "
        else:
            runs_str = ""
        avg_str = f"{r['avg_score']}/10"
        range_str = f"{r['worst_score']}-{r['best_score']}" if total_runs > 1 else f"{r['best_score']}/10"
        comment = r.get("best_comment", "")
        max_comment = 30 if total_runs > 1 else 40
        if len(comment) > max_comment:
            comment = comment[:max_comment - 3] + "..."
        print(f"{r['id']:<20} {status:<12} {runs_str}{avg_str:<10} {range_str:<10} {comment}")

    print("-" * 80)
    parts = [f"Всего: {total}"]
    parts.append(f"Стабильно пройдено: {passed}")
    if flaky:
        parts.append(f"Нестабильно: {flaky}")
    parts.append(f"Провалено: {failed}")
    if errors:
        parts.append(f"Ошибки: {errors}")
    print(" | ".join(parts))
    print(f"Средний балл: {overall_avg:.1f}/10")
    print("=" * 80)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Тестирование LocalScript: прогон кейсов + оценка через GPT-5.4",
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
        help="Модель OpenAI для оценки (default: gpt-5.4)",
    )
    parser.add_argument(
        "--output",
        default="test/results.json",
        help="Путь для сохранения результатов в JSON (default: test/results.json)",
    )
    parser.add_argument(
        "--case",
        nargs="*",
        help="ID конкретных кейсов для запуска (по умолчанию — все)",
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
        help="Пропустить оценку через OpenAI (только прогон API)",
    )
    args = parser.parse_args()

    # Filter cases
    if args.case:
        cases = [c for c in TEST_CASES if c.id in args.case]
        unknown = set(args.case) - {c.id for c in cases}
        if unknown:
            print(f"Неизвестные кейсы: {unknown}")
            print(f"Доступные: {[c.id for c in TEST_CASES]}")
            sys.exit(1)
    else:
        cases = TEST_CASES

    total_runs = max(1, args.runs)

    # Health check
    print(f"Проверка доступности API: {args.base_url}")
    try:
        health = httpx.get(f"{args.base_url}/health", timeout=10.0)
        health_data = health.json()
        print(f"  Статус: {health_data.get('status', '?')}")
        ollama = health_data.get("ollama", {})
        print(f"  Ollama: {ollama.get('status', '?')} (модель: {ollama.get('model', '?')})")
    except Exception as e:
        print(f"  ОШИБКА: не удалось подключиться к API — {e}")
        sys.exit(1)

    # Set up evaluator
    evaluator: Evaluator | None = None
    if not args.skip_eval:
        if not args.openai_key:
            print("\nВНИМАНИЕ: OpenAI ключ не задан. Оценка будет пропущена.")
            print("  Укажите через --openai-key или env OPENAI_API_KEY\n")
        else:
            evaluator = Evaluator(api_key=args.openai_key, model=args.model)
            print(f"\nОценка: {args.model}")

    # Run tests
    total_attempts = len(cases) * total_runs
    print(f"\nЗапуск {len(cases)} тестов x {total_runs} прогон(ов) = {total_attempts} запросов\n")
    aggregated: list[dict] = []

    for i, case in enumerate(cases, 1):
        print(f"[{i}/{len(cases)}] {case.name}")
        attempts = []
        for run_idx in range(1, total_runs + 1):
            attempt = run_single_attempt(case, args.base_url, evaluator, run_idx, total_runs)
            attempts.append(attempt)
        agg = aggregate_runs(case, attempts)
        aggregated.append(agg)
        if total_runs > 1:
            print(f"  → {agg['status'].upper()} (avg={agg['avg_score']}/10, {agg['pass_count']}/{total_runs} passed)")
        print()

    # Summary
    print_summary(aggregated, total_runs)

    # Save results
    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    report = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "base_url": args.base_url,
        "eval_model": args.model if evaluator else None,
        "runs_per_case": total_runs,
        "total_cases": len(cases),
        "passed": sum(1 for r in aggregated if r["status"] == "pass"),
        "flaky": sum(1 for r in aggregated if r["status"] == "flaky"),
        "failed": sum(1 for r in aggregated if r["status"] == "fail"),
        "results": aggregated,
    }

    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"\nДетальные результаты сохранены: {output_path}")


if __name__ == "__main__":
    main()
