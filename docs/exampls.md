

## Один типовой запрос пользователя.

Найди медиану числовых значений в поле latencyMs у массива замеров wf.vars.samples.
{
  "wf": {
    "vars": {
      "samples": [
        {"latencyMs": 12},
        {"latencyMs": 45},
        {"latencyMs": 33},
        {"latencyMs": 1},
        {"latencyMs": 8}
      ]
    }
  }
}

## Использование базы знаний
/save


## использование шаблонов
API
{"wf": {"vars": {"emails": ["user1@example.com", "user2@example.com", "user3@example.com"]}}}
Из полученного списка email получи последний.


## Итерация
оставь в новом массиве только положительные числа из values
{"wf": {"vars": {"values": [-2, 5, 0, 10, -1, 11, 3, 4]}}}

а теперь оставь еще только простые числа 