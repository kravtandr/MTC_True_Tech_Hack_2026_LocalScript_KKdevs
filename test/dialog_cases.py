"""
Dialogue test cases for LocalScript /chat endpoint.

These scenarios exercise clarification, multi-turn refinement, and follow-up
handling using an LLM-simulated user.
"""

from dataclasses import dataclass, field
from typing import Literal, Optional


AssistantExpectation = Literal["clarification", "code", "conversation", "any"]


@dataclass
class DialogueStage:
    id: str
    name: str
    user_goal: str
    fallback_user_message: str
    expected_assistant: AssistantExpectation = "any"
    context: Optional[dict] = None


@dataclass
class DialogueCase:
    id: str
    name: str
    description: str
    final_task_description: str
    final_expected_code: str
    stages: list[DialogueStage] = field(default_factory=list)
    require_clarification: bool = False
    require_followup: bool = False


_ORDERS_CONTEXT = {
    "wf": {
        "vars": {
            "orders": [
                {"amount": 100, "status": "completed"},
                {"amount": 50, "status": "new"},
                {"amount": 30, "status": "completed"},
            ]
        }
    }
}

_PARSED_CSV_CONTEXT = {
    "wf": {
        "vars": {
            "parsedCsv": [
                {"SKU": "A001", "Discount": "10%", "Markdown": ""},
                {"SKU": "A002", "Discount": "", "Markdown": "5%"},
                {"SKU": "A113", "Discount": None, "Markdown": None},
                {"SKU": "A114", "Discount": "", "Markdown": ""},
            ]
        }
    }
}


DIALOG_CASES: list[DialogueCase] = [
    DialogueCase(
        id="dialog_orders_clarify_and_refine",
        name="Уточнение и доработка по заказам",
        description=(
            "Проверяет, что система сначала задает уточняющий вопрос по "
            "неоднозначному запросу, затем генерирует решение и умеет "
            "доработать формат результата по follow-up запросу."
        ),
        final_task_description=(
            "По данным из wf.vars.orders нужно вернуть таблицу с total и count "
            "только для заказов со статусом completed."
        ),
        final_expected_code=(
            'local total = 0\n'
            'local count = 0\n'
            'for _, order in ipairs(wf.vars.orders) do\n'
            '  if order.status == "completed" then\n'
            '    total = total + (tonumber(order.amount) or 0)\n'
            '    count = count + 1\n'
            '  end\n'
            'end\n'
            'return {total = total, count = count}'
        ),
        require_clarification=True,
        require_followup=True,
        stages=[
            DialogueStage(
                id="ambiguous_request",
                name="Неоднозначный старт",
                user_goal=(
                    "Напиши короткий неоднозначный пользовательский запрос про "
                    "обработку заказов. Не указывай точный путь wf.vars, не "
                    "раскрывай поля amount/status и не описывай формат ответа. "
                    "Сообщение должно естественно провоцировать уточняющий вопрос."
                ),
                fallback_user_message="Обработай заказы.",
                expected_assistant="clarification",
            ),
            DialogueStage(
                id="provide_missing_details",
                name="Ответ на уточнение",
                user_goal=(
                    "Ответь на уточнение пользователя так, чтобы стало ясно: "
                    "заказы лежат в wf.vars.orders, у каждого заказа есть поля "
                    "amount и status, нужна общая сумма только по completed. "
                    "Если ассистент не задал вопрос, просто сообщи эти детали "
                    "как недостающий контекст."
                ),
                fallback_user_message=(
                    "Заказы лежат в wf.vars.orders, у каждого есть amount и "
                    'status. Нужна общая сумма только по статусу "completed".'
                ),
                expected_assistant="code",
                context=_ORDERS_CONTEXT,
            ),
            DialogueStage(
                id="refine_output_shape",
                name="Доработка формата ответа",
                user_goal=(
                    "Попроси доработать предыдущее решение: вместо одного числа "
                    "нужно вернуть таблицу/объект с полями total и count, где "
                    "count — количество completed-заказов."
                ),
                fallback_user_message=(
                    "Хорошо, но теперь верни не число, а таблицу с полями "
                    '{"total": сумма, "count": количество completed-заказов}.'
                ),
                expected_assistant="code",
                context=_ORDERS_CONTEXT,
            ),
        ],
    ),
    DialogueCase(
        id="dialog_filter_followup",
        name="Фильтрация массива и follow-up ограничение",
        description=(
            "Проверяет, что система генерирует решение по явному запросу и "
            "корректно модифицирует его после дополнительного ограничения."
        ),
        final_task_description=(
            "Нужно отфильтровать parsedCsv: оставить элементы, у которых есть "
            'Discount или Markdown, и дополнительно только те, где SKU начинается с "A00".'
        ),
        final_expected_code=(
            'local result = _utils.array.new()\n'
            'local items = wf.vars.parsedCsv\n'
            'for _, item in ipairs(items) do\n'
            '  if ((item.Discount ~= "" and item.Discount ~= nil) '
            'or (item.Markdown ~= "" and item.Markdown ~= nil)) '
            'and item.SKU and string.sub(item.SKU, 1, 3) == "A00" then\n'
            '    table.insert(result, item)\n'
            '  end\n'
            'end\n'
            'return result'
        ),
        require_clarification=False,
        require_followup=True,
        stages=[
            DialogueStage(
                id="initial_filter",
                name="Первичный запрос",
                user_goal=(
                    "Попроси отфильтровать массив parsedCsv так, чтобы "
                    "остались элементы, у которых есть значения в Discount "
                    "или Markdown. Сформулируй запрос естественно и кратко."
                ),
                fallback_user_message=(
                    "Отфильтруй элементы из массива, чтобы включить только те, "
                    "у которых есть значения в полях Discount или Markdown."
                ),
                expected_assistant="code",
                context=_PARSED_CSV_CONTEXT,
            ),
            DialogueStage(
                id="followup_sku_prefix",
                name="Follow-up ограничение",
                user_goal=(
                    "Попроси доработать прошлый результат: дополнительно "
                    'оставлять только элементы, где SKU начинается с "A00".'
                ),
                fallback_user_message=(
                    'Хорошо, теперь также отфильтруй элементы, где SKU начинается с "A00".'
                ),
                expected_assistant="code",
                context=_PARSED_CSV_CONTEXT,
            ),
        ],
    ),
]
