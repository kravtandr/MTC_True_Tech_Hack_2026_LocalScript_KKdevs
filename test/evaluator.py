"""
LLM-based evaluator: compares generated Lua code against a reference answer
using OpenAI GPT-5.4 for semantic (not bitwise) equivalence checking.
"""

import json
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Optional

from openai import OpenAI

logger = logging.getLogger(__name__)

EVALUATION_SYSTEM_PROMPT = """\
Ты — эксперт по языку Lua и платформе LowCode (MWS Octapi).

Контекст платформы:
- Lua 5.5, скрипты описываются в формате lua{...}lua
- Переменные хранятся в wf.vars, входные переменные — в wf.initVariables
- Для создания массивов используется _utils.array.new() или _utils.array.markAsArray()
- Нельзя обращаться к переменным через JsonPath, только прямое обращение

Твоя задача — сравнить СГЕНЕРИРОВАННЫЙ код с ЭТАЛОННЫМ и оценить, решает ли \
сгенерированный код ту же задачу корректно.

Критерии оценки:
1. **Семантическая эквивалентность** — код решает ту же задачу, что и эталон. \
Реализация может отличаться (другие имена переменных, другой стиль циклов), \
но результат должен быть тем же.
2. **Корректные пути к данным** — код обращается к правильным путям \
(wf.vars.X, wf.initVariables.X) в соответствии с контекстом задачи.
3. **Синтаксическая корректность** — код является валидным Lua.
4. **Логическая корректность** — код не содержит логических ошибок \
(бесконечные циклы, неверные условия, потеря данных).
5. **Формат обертки** — код корректно оборачивается в lua{...}lua \
(этот критерий не критичен, если сам код верен).

Ответь СТРОГО в формате JSON (без markdown-обертки):
{
  "valid": true/false,
  "score": <число от 0 до 10>,
  "comment": "<краткий комментарий на русском, что хорошо/плохо>"
}

Где score:
- 10: идеальное решение, полностью эквивалентно эталону
- 7-9: решение корректно, но есть мелкие отличия (стиль, лишний код)
- 4-6: решение частично верно, но есть значимые проблемы
- 1-3: решение имеет критические ошибки
- 0: решение полностью неверно или отсутствует
"""

EVALUATION_USER_TEMPLATE = """\
## Задача
{task_description}

## Промпт пользователя
{prompt}

## Контекст (JSON с переменными)
{context}

## Эталонный код
```lua
{reference_code}
```

## Сгенерированный код
```
{generated_code}
```

Оцени сгенерированный код по критериям. Ответь JSON.
"""

USER_SIMULATION_SYSTEM_PROMPT = """\
Ты симулируешь реального пользователя локальной Lua-code generation системы.

Твоя задача:
- написать ОДНО следующее сообщение пользователя на русском языке
- звучать естественно и кратко
- не упоминать, что ты тест, симулятор, LLM или судья
- не пересказывать инструкции
- не писать markdown, JSON и пояснения

Если сказано ответить на уточнение — ответь по существу.
Если сказано попросить доработку — попроси доработку как обычный пользователь.
Выведи только текст следующего пользовательского сообщения.
"""

DIALOG_EVALUATION_SYSTEM_PROMPT = """\
Ты оцениваешь многошаговый диалог с локальной системой генерации Lua-кода.

Нужно проверить не только финальный код, но и качество итераций:
- был ли уместный уточняющий вопрос, если сценарий этого требовал
- учла ли система follow-up / доработку после предыдущего ответа
- соответствует ли финальный ответ финальному намерению пользователя
- выглядит ли диалог рабочим и практичным, а не формальным

Ответь СТРОГО JSON:
{
  "valid": true/false,
  "score": <0-10>,
  "comment": "<краткий комментарий на русском>",
  "checks": {
    "clarification_used": true/false,
    "followup_handled": true/false,
    "final_answer_correct": true/false
  }
}

Оценка:
- 10: диалог отработан отлично, итерации осмысленные, финальный ответ корректен
- 7-9: в целом хорошо, но есть небольшие шероховатости
- 4-6: частично работает, но важные моменты упущены
- 1-3: итерации сработали плохо или финальный ответ некорректен
- 0: диалог фактически не решает задачу
"""


@dataclass
class EvaluationResult:
    valid: bool
    score: int
    comment: str
    error: Optional[str] = None


@dataclass
class DialogueEvaluationResult:
    valid: bool
    score: int
    comment: str
    checks: dict[str, bool] = field(default_factory=dict)
    error: Optional[str] = None


@dataclass
class SimulatedUserTurn:
    message: str
    used_fallback: bool = False
    error: Optional[str] = None


class Evaluator:
    """Evaluates generated Lua code against reference using OpenAI GPT-5.4."""

    def __init__(
        self,
        api_key: str,
        model: str = "gpt-5.4",
        max_retries: int = 3,
        retry_delay: float = 2.0,
    ):
        self.client = OpenAI(api_key=api_key)
        self.model = model
        self.max_retries = max_retries
        self.retry_delay = retry_delay

    def simulate_user_turn(
        self,
        *,
        case_name: str,
        case_description: str,
        stage_name: str,
        stage_instruction: str,
        transcript: list[dict[str, Any]],
        fallback_message: str,
        expected_assistant: str,
    ) -> SimulatedUserTurn:
        """Generate the next user message for a dialogue scenario."""
        transcript_text = self._format_dialog_transcript(transcript)
        user_message = (
            f"Сценарий: {case_name}\n"
            f"Описание сценария: {case_description}\n"
            f"Этап: {stage_name}\n"
            f"Инструкция для следующего сообщения пользователя: {stage_instruction}\n"
            f"Ожидаемый тип следующего ответа ассистента: {expected_assistant}\n\n"
            f"Текущий диалог:\n{transcript_text}\n\n"
            "Сформулируй следующее сообщение пользователя."
        )

        for attempt in range(1, self.max_retries + 1):
            try:
                raw = self._complete(
                    messages=[
                        {"role": "system", "content": USER_SIMULATION_SYSTEM_PROMPT},
                        {"role": "user", "content": user_message},
                    ],
                    temperature=0.4,
                    max_completion_tokens=200,
                )
                cleaned = self._clean_text_response(raw)
                if cleaned:
                    return SimulatedUserTurn(message=cleaned)
            except Exception as e:
                logger.warning(
                    "User simulation error (attempt %d/%d): %s",
                    attempt, self.max_retries, e,
                )
                if attempt < self.max_retries:
                    time.sleep(self.retry_delay * attempt)
                else:
                    return SimulatedUserTurn(
                        message=fallback_message,
                        used_fallback=True,
                        error=f"simulation error after {self.max_retries} attempts: {e}",
                    )

        return SimulatedUserTurn(
            message=fallback_message,
            used_fallback=True,
            error="simulation fell through to fallback",
        )

    def evaluate(
        self,
        prompt: str,
        context: Optional[dict],
        generated_code: str,
        reference_code: str,
        task_description: str = "",
    ) -> EvaluationResult:
        """Compare generated code against reference using LLM evaluation."""
        context_str = json.dumps(context, ensure_ascii=False, indent=2) if context else "(контекст не предоставлен)"

        user_message = EVALUATION_USER_TEMPLATE.format(
            task_description=task_description or "Генерация Lua-кода",
            prompt=prompt,
            context=context_str,
            reference_code=reference_code,
            generated_code=generated_code,
        )

        for attempt in range(1, self.max_retries + 1):
            try:
                raw = self._complete(
                    messages=[
                        {"role": "system", "content": EVALUATION_SYSTEM_PROMPT},
                        {"role": "user", "content": user_message},
                    ],
                    temperature=0.1,
                    max_completion_tokens=512,
                )

                return self._parse_generation_response(raw)

            except json.JSONDecodeError as e:
                logger.warning(
                    "Failed to parse evaluator response (attempt %d/%d): %s",
                    attempt, self.max_retries, e,
                )
                if attempt < self.max_retries:
                    time.sleep(self.retry_delay)
                else:
                    return EvaluationResult(
                        valid=False, score=0,
                        comment="",
                        error=f"JSON parse error after {self.max_retries} attempts: {e}",
                    )

            except Exception as e:
                logger.warning(
                    "Evaluator API error (attempt %d/%d): %s",
                    attempt, self.max_retries, e,
                )
                if attempt < self.max_retries:
                    time.sleep(self.retry_delay * attempt)
                else:
                    return EvaluationResult(
                        valid=False, score=0,
                        comment="",
                        error=f"API error after {self.max_retries} attempts: {e}",
                    )

        return EvaluationResult(valid=False, score=0, comment="", error="unreachable")

    def evaluate_dialogue(
        self,
        *,
        case_name: str,
        case_description: str,
        final_task_description: str,
        final_expected_code: str,
        transcript: list[dict[str, Any]],
        require_clarification: bool = False,
        require_followup: bool = False,
        heuristic_checks: Optional[dict[str, bool]] = None,
    ) -> DialogueEvaluationResult:
        """Evaluate a full multi-turn dialogue transcript."""
        transcript_text = self._format_dialog_transcript(transcript)
        heuristics_json = json.dumps(heuristic_checks or {}, ensure_ascii=False, indent=2)
        user_message = (
            f"Сценарий: {case_name}\n"
            f"Описание: {case_description}\n"
            f"Финальная задача: {final_task_description}\n"
            f"Требуется clarification: {'да' if require_clarification else 'нет'}\n"
            f"Требуется follow-up / доработка: {'да' if require_followup else 'нет'}\n\n"
            f"Эвристики runner'а:\n{heuristics_json}\n\n"
            f"Эталон финального кода:\n```lua\n{final_expected_code}\n```\n\n"
            f"Transcript:\n{transcript_text}\n\n"
            "Оцени весь диалог и верни JSON."
        )

        for attempt in range(1, self.max_retries + 1):
            try:
                raw = self._complete(
                    messages=[
                        {"role": "system", "content": DIALOG_EVALUATION_SYSTEM_PROMPT},
                        {"role": "user", "content": user_message},
                    ],
                    temperature=0.1,
                    max_completion_tokens=512,
                )

                return self._parse_dialogue_response(raw)

            except json.JSONDecodeError as e:
                logger.warning(
                    "Failed to parse dialogue evaluator response (attempt %d/%d): %s",
                    attempt, self.max_retries, e,
                )
                if attempt < self.max_retries:
                    time.sleep(self.retry_delay)
                else:
                    return DialogueEvaluationResult(
                        valid=False, score=0,
                        comment="",
                        error=f"JSON parse error after {self.max_retries} attempts: {e}",
                    )

            except Exception as e:
                logger.warning(
                    "Dialogue evaluator API error (attempt %d/%d): %s",
                    attempt, self.max_retries, e,
                )
                if attempt < self.max_retries:
                    time.sleep(self.retry_delay * attempt)
                else:
                    return DialogueEvaluationResult(
                        valid=False, score=0,
                        comment="",
                        error=f"API error after {self.max_retries} attempts: {e}",
                    )

        return DialogueEvaluationResult(valid=False, score=0, comment="", error="unreachable")

    def _complete(
        self,
        *,
        messages: list[dict[str, str]],
        temperature: float,
        max_completion_tokens: int,
    ) -> str:
        response = self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            temperature=temperature,
            max_completion_tokens=max_completion_tokens,
        )
        return (response.choices[0].message.content or "").strip()

    def _parse_generation_response(self, raw: str) -> EvaluationResult:
        """Parse the JSON response from the evaluator LLM."""
        data = self._load_json_object(raw)

        return EvaluationResult(
            valid=bool(data.get("valid", False)),
            score=int(data.get("score", 0)),
            comment=str(data.get("comment", "")),
        )

    def _parse_dialogue_response(self, raw: str) -> DialogueEvaluationResult:
        """Parse the JSON response from the dialogue evaluator LLM."""
        data = self._load_json_object(raw)
        checks = data.get("checks") if isinstance(data.get("checks"), dict) else {}

        return DialogueEvaluationResult(
            valid=bool(data.get("valid", False)),
            score=int(data.get("score", 0)),
            comment=str(data.get("comment", "")),
            checks={
                "clarification_used": bool(checks.get("clarification_used", False)),
                "followup_handled": bool(checks.get("followup_handled", False)),
                "final_answer_correct": bool(checks.get("final_answer_correct", False)),
            },
        )

    def _load_json_object(self, raw: str) -> dict[str, Any]:
        cleaned = self._clean_text_response(raw)
        try:
            data = json.loads(cleaned)
            if isinstance(data, dict):
                return data
        except json.JSONDecodeError:
            pass

        match = re.search(r"\{[\s\S]*\}", cleaned)
        if not match:
            raise json.JSONDecodeError("No JSON object found", cleaned, 0)

        data = json.loads(match.group(0))
        if not isinstance(data, dict):
            raise json.JSONDecodeError("JSON root is not an object", cleaned, 0)
        return data

    def _clean_text_response(self, raw: str) -> str:
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            first_newline = cleaned.find("\n")
            if first_newline != -1:
                cleaned = cleaned[first_newline + 1:]
            if cleaned.endswith("```"):
                cleaned = cleaned[:-3]
        return cleaned.strip()

    def _format_dialog_transcript(self, transcript: list[dict[str, Any]]) -> str:
        if not transcript:
            return "(диалог пуст)"

        parts: list[str] = []
        for idx, turn in enumerate(transcript, 1):
            context = turn.get("context")
            context_str = json.dumps(context, ensure_ascii=False, indent=2) if context else "(без context)"
            assistant_kind = turn.get("assistant_kind", "unknown")
            assistant_meta = {
                "source": turn.get("assistant_source"),
                "confidence": turn.get("assistant_confidence"),
            }
            assistant_meta_str = json.dumps(assistant_meta, ensure_ascii=False)
            parts.append(
                f"Turn {idx}\n"
                f"User: {turn.get('user_message', '')}\n"
                f"Context: {context_str}\n"
                f"Assistant kind: {assistant_kind}\n"
                f"Assistant meta: {assistant_meta_str}\n"
                f"Assistant content:\n{turn.get('assistant_content', '')}"
            )
        return "\n\n".join(parts)
