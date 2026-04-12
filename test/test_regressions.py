import asyncio
import sys
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.agents import context_analyzer
from app.agents.critic import _parse_review
from app.agents.final_judge import _parse as parse_final_judge
from app.agents.syntax_validator import validate
from app import pipeline
from app.pipeline import _detect_code_followup
from dialog_cases import DIALOG_CASES
from app.knowledge.examples import EXAMPLES
from app.knowledge.hardcoded_patterns import match_pattern


class SyntaxValidatorRegressionTests(unittest.TestCase):
    def test_allows_local_variable_named_os(self):
        code = '\n'.join([
            'local os = "-"',
            'local offset = 0',
            'if os == "-" then offset = -offset end',
            'return offset',
        ])

        valid, error = validate(code)

        self.assertTrue(valid, error)

    def test_unix_timestamp_seed_example_passes_validation(self):
        code = next(ex["code"] for ex in EXAMPLES if ex["id"] == "ex_08_unix_timestamp")

        valid, error = validate(code)

        self.assertTrue(valid, error)


class PatternRegressionTests(unittest.TestCase):
    def test_filter_pattern_resolves_placeholders(self):
        prompt = (
            "Отфильтруй элементы из массива, чтобы включить только те, "
            "у которых есть значения в полях Discount или Markdown."
        )
        context = {
            "wf": {
                "vars": {
                    "parsedCsv": [
                        {"Discount": "10%", "Markdown": ""},
                        {"Discount": "", "Markdown": "5%"},
                    ]
                }
            }
        }

        analyzed = context_analyzer.analyze(prompt, context)
        matched = match_pattern(prompt, analyzed["var_map"])

        self.assertIsNotNone(matched)
        self.assertNotIn("__", matched["code"])
        self.assertNotIn("{condition}", matched["code"])

    def test_followup_filter_prompt_ignores_embedded_code_noise(self):
        prompt = (
            "Текущий код (Lua), сгенерированный ранее:\n"
            "```lua\n"
            "local result = _utils.array.new()\n"
            "local items = wf.vars.parsedCsv\n"
            "for _, item in ipairs(items) do\n"
            "  if (item.Discount ~= \"\" and item.Discount ~= nil) or "
            "(item.Markdown ~= \"\" and item.Markdown ~= nil) then\n"
            "    table.insert(result, item)\n"
            "  end\n"
            "end\n"
            "return result\n"
            "```\n\n"
            "Запрос пользователя: Хорошо, теперь также отфильтруй элементы, "
            "где SKU начинается с \"A00\"."
        )
        context = {
            "wf": {
                "vars": {
                    "parsedCsv": [
                        {"SKU": "A001", "Discount": "10%", "Markdown": ""},
                        {"SKU": "A002", "Discount": "", "Markdown": "5%"},
                    ]
                }
            }
        }

        analyzed = context_analyzer.analyze(prompt, context)
        matched = match_pattern(prompt, analyzed["var_map"])

        self.assertIsNotNone(matched)
        self.assertEqual(matched["pattern_name"], "filter_array")
        self.assertIn('string.sub(item.SKU, 1, 3) == "A00"', matched["code"])

    def test_add_squared_prompt_has_deterministic_fast_path(self):
        matched = match_pattern("Добавь переменную с квадратом числа", {})

        self.assertIsNotNone(matched)
        self.assertEqual(matched["pattern_name"], "square_literal_default")
        self.assertEqual(matched["code"], "local n = tonumber('5')\nreturn n * n")


class QualityGateRegressionTests(unittest.TestCase):
    def test_final_judge_does_not_fail_open_on_non_json_response(self):
        verdict = parse_final_judge(
            'accepted: false, comment: "code does not solve the task"',
            prompt="Посчитай сумму значений",
            code="return wf.vars.items[1]",
        )

        self.assertFalse(verdict["accepted"])
        self.assertIn("does not solve", verdict["comment"])

    def test_critic_review_can_parse_json_like_text(self):
        review = _parse_review(
            'has_issues: true, severity: "critical", issues: ["missing return"]',
            prompt="Отфильтруй массив",
            code="local result = {}",
            var_map={},
        )

        self.assertTrue(review["has_issues"])
        self.assertEqual(review["severity"], "critical")
        self.assertIn("missing return", review["issues"])


class DialogueCaseConstraintTests(unittest.TestCase):
    def test_dialog_expected_code_matches_public_sample_constraints(self):
        for case in DIALOG_CASES:
            with self.subTest(case=case.id):
                valid, error = validate(case.final_expected_code)

                self.assertTrue(valid, error)
                self.assertNotIn("$.", case.final_expected_code)
                self.assertIn("return", case.final_expected_code)

    def test_filter_dialog_uses_lowcode_array_construction(self):
        filter_case = next(case for case in DIALOG_CASES if case.id == "dialog_filter_followup")

        self.assertIn("_utils.array.new()", filter_case.final_expected_code)
        self.assertIn("table.insert(result, item)", filter_case.final_expected_code)


class PipelineFollowupRegressionTests(unittest.TestCase):
    def test_followup_detector_extracts_previous_code(self):
        history = [
            {"role": "user", "content": "Отфильтруй parsedCsv по Discount или Markdown."},
            {
                "role": "assistant",
                "content": (
                    "lua{local result = _utils.array.new()\n"
                    "table.insert(result, wf.vars.parsedCsv[1])\n"
                    "return result}lua"
                ),
            },
        ]

        is_followup, enriched_prompt, previous_code = _detect_code_followup(
            'Хорошо, теперь также оставь только SKU, которые начинаются с "A00".',
            history,
        )

        self.assertTrue(is_followup)
        self.assertIn("Запрос пользователя:", enriched_prompt)
        self.assertIn("table.insert(result, wf.vars.parsedCsv[1])", previous_code)

    def test_pipeline_returns_followup_source_on_fast_path(self):
        history = [
            {"role": "user", "content": "Отфильтруй parsedCsv по Discount или Markdown."},
            {
                "role": "assistant",
                "content": (
                    "lua{local result = _utils.array.new()\n"
                    "table.insert(result, wf.vars.parsedCsv[1])\n"
                    "return result}lua"
                ),
            },
        ]

        with patch(
            "app.pipeline.refiner.apply_followup",
            new=AsyncMock(return_value="local result = _utils.array.new()\nreturn result"),
        ) as apply_mock, patch(
            "app.pipeline.final_judge.judge",
            new=AsyncMock(return_value={"accepted": True, "comment": ""}),
        ) as judge_mock:
            result = asyncio.run(
                pipeline.run(
                    prompt='Хорошо, теперь также оставь только SKU, которые начинаются с "A00".',
                    context=None,
                    history=history,
                    chat_mode=True,
                )
            )

        self.assertEqual(result["source"], "followup")
        self.assertTrue(result["code"].startswith("lua{"))
        apply_mock.assert_awaited_once()
        judge_mock.assert_awaited_once()


if __name__ == "__main__":
    unittest.main()
