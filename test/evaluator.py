"""
LLM-based evaluator: compares generated Lua code against a reference answer
using OpenAI GPT-5.4 for semantic (not bitwise) equivalence checking.
"""

import json
import logging
import time
from dataclasses import dataclass
from typing import Optional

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


@dataclass
class EvaluationResult:
    valid: bool
    score: int
    comment: str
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
                response = self.client.chat.completions.create(
                    model=self.model,
                    messages=[
                        {"role": "system", "content": EVALUATION_SYSTEM_PROMPT},
                        {"role": "user", "content": user_message},
                    ],
                    temperature=0.1,
                    max_completion_tokens=512,
                )

                raw = response.choices[0].message.content.strip()
                return self._parse_response(raw)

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

    def _parse_response(self, raw: str) -> EvaluationResult:
        """Parse the JSON response from the evaluator LLM."""
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            first_newline = cleaned.index("\n")
            cleaned = cleaned[first_newline + 1:]
            if cleaned.endswith("```"):
                cleaned = cleaned[:-3]
            cleaned = cleaned.strip()

        data = json.loads(cleaned)

        return EvaluationResult(
            valid=bool(data.get("valid", False)),
            score=int(data.get("score", 0)),
            comment=str(data.get("comment", "")),
        )
