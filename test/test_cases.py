"""
Test cases for LocalScript Lua code generation evaluation.

Покрытие: 8 кейсов публичной выборки (Публичная выборка LocalScript) +
дополнительные производные сценарии в духе task.md (wf.vars, wf.initVariables,
итерации, строки, таблицы). Всего до 30 кейсов.
Каждый кейс: prompt, context (опционально), expected_code, description.
"""

from dataclasses import dataclass, field
from typing import Optional


@dataclass
class TestCase:
    id: str
    name: str
    prompt: str
    expected_code: str
    description: str
    context: Optional[dict] = field(default=None)


TEST_CASES: list[TestCase] = [
    # ── Public sample cases (1-8) ────────────────────────────────────────────

    TestCase(
        id="last_element",
        name="Последний элемент массива",
        prompt="Из полученного списка email получи последний.",
        context={
            "wf": {
                "vars": {
                    "emails": [
                        "user1@example.com",
                        "user2@example.com",
                        "user3@example.com",
                    ]
                }
            }
        },
        expected_code='return wf.vars.emails[#wf.vars.emails]',
        description="Получить последний элемент массива через оператор #",
    ),

    TestCase(
        id="counter",
        name="Счетчик попыток",
        prompt="Увеличивай значение переменной try_count_n на каждой итерации",
        context={
            "wf": {
                "vars": {
                    "try_count_n": 3
                }
            }
        },
        expected_code='return wf.vars.try_count_n + 1',
        description="Инкремент числовой переменной на 1",
    ),

    TestCase(
        id="clear_fields",
        name="Очистка значений в переменных",
        prompt=(
            "Для полученных данных из предыдущего REST запроса "
            "очисти значения переменных ID, ENTITY_ID, CALL"
        ),
        context={
            "wf": {
                "vars": {
                    "RESTbody": {
                        "result": [
                            {
                                "ID": 123,
                                "ENTITY_ID": 456,
                                "CALL": "example_call_1",
                                "OTHER_KEY_1": "value1",
                                "OTHER_KEY_2": "value2",
                            },
                            {
                                "ID": 789,
                                "ENTITY_ID": 101,
                                "CALL": "example_call_2",
                                "EXTRA_KEY_1": "value3",
                                "EXTRA_KEY_2": "value4",
                            },
                        ]
                    }
                }
            }
        },
        expected_code=(
            'result = wf.vars.RESTbody.result\n'
            'for _, filteredEntry in pairs(result) do\n'
            '  for key, value in pairs(filteredEntry) do\n'
            '    if key ~= "ID" and key ~= "ENTITY_ID" and key ~= "CALL" then\n'
            '      filteredEntry[key] = nil\n'
            '    end\n'
            '  end\n'
            'end\n'
            'return result'
        ),
        description=(
            "Итерация по массиву объектов, удаление всех полей "
            "кроме указанных (ID, ENTITY_ID, CALL)"
        ),
    ),

    TestCase(
        id="iso8601",
        name="Приведение времени к ISO 8601",
        prompt=(
            "Преобразуй время из формата 'YYYYMMDD' и 'HHMMSS' "
            "в строку в формате ISO 8601 с использованием Lua."
        ),
        context={
            "wf": {
                "vars": {
                    "json": {
                        "IDOC": {
                            "ZCDF_HEAD": {
                                "DELIVERY": "123456789",
                                "SUBJECT": "Order Confirmation",
                                "DATUM": "20231015",
                                "TIME": "153000",
                                "STATUS": "Confirmed",
                                "ROUTE": "Route 66",
                                "ROUTE_TXT": "Main Distribution Route",
                                "ZCDF_PACKAGES": [
                                    {
                                        "id": "PKG001",
                                        "number": "EXIDV001",
                                        "weight": "10",
                                        "volume": "50",
                                        "length": "100",
                                        "width": "50",
                                        "height": "30",
                                        "items": [
                                            {"sku": "SKU001", "externalId": "MAT001", "quantity": "5", "weight": "2"},
                                            {"sku": "SKU002", "externalId": "MAT002", "quantity": "3", "weight": "1"},
                                        ],
                                    },
                                    {
                                        "id": "PKG002",
                                        "number": "EXIDV002",
                                        "weight": "20",
                                        "volume": "60",
                                        "length": "120",
                                        "width": "60",
                                        "height": "40",
                                        "items": [
                                            {"sku": "SKU003", "externalId": "MAT003", "quantity": "10", "weight": "2"},
                                        ],
                                    },
                                ],
                            }
                        }
                    }
                }
            }
        },
        expected_code=(
            'DATUM = wf.vars.json.IDOC.ZCDF_HEAD.DATUM\n'
            'TIME = wf.vars.json.IDOC.ZCDF_HEAD.TIME\n'
            'local function safe_sub(str, start, finish)\n'
            '  local s = string.sub(str, start, math.min(finish, #str))\n'
            '  return s ~= "" and s or "00"\n'
            'end\n'
            'year = safe_sub(DATUM, 1, 4)\n'
            'month = safe_sub(DATUM, 5, 6)\n'
            'day = safe_sub(DATUM, 7, 8)\n'
            'hour = safe_sub(TIME, 1, 2)\n'
            'minute = safe_sub(TIME, 3, 4)\n'
            'second = safe_sub(TIME, 5, 6)\n'
            "iso_date = string.format(\n"
            "  '%s-%s-%sT%s:%s:%s.00000Z',\n"
            '  year, month, day,\n'
            '  hour, minute, second\n'
            ')\n'
            'return iso_date'
        ),
        description=(
            "Парсинг строк DATUM (YYYYMMDD) и TIME (HHMMSS), "
            "сборка ISO 8601 через string.format"
        ),
    ),

    TestCase(
        id="ensure_array",
        name="Проверка типа данных (ensureArray)",
        prompt=(
            "Как преобразовать структуру данных так, чтобы все элементы items "
            "в ZCDF_PACKAGES всегда были представлены в виде массивов, "
            "даже если они изначально не являются массивами"
        ),
        context={
            "wf": {
                "vars": {
                    "json": {
                        "IDOC": {
                            "ZCDF_HEAD": {
                                "ZCDF_PACKAGES": [
                                    {"items": [{"sku": "A"}, {"sku": "B"}]},
                                    {"items": {"sku": "C"}},
                                ]
                            }
                        }
                    }
                }
            }
        },
        expected_code=(
            'function ensureArray(t)\n'
            '  if type(t) ~= "table" then\n'
            '    return {t}\n'
            '  end\n'
            '  local isArray = true\n'
            '  for k, v in pairs(t) do\n'
            '    if type(k) ~= "number" or math.floor(k) ~= k then\n'
            '      isArray = false\n'
            '      break\n'
            '    end\n'
            '  end\n'
            '  return isArray and t or {t}\n'
            'end\n'
            'function ensureAllItemsAreArrays(objectsArray)\n'
            '  if type(objectsArray) ~= "table" then\n'
            '    return objectsArray\n'
            '  end\n'
            '  for _, obj in ipairs(objectsArray) do\n'
            '    if type(obj) == "table" and obj.items then\n'
            '      obj.items = ensureArray(obj.items)\n'
            '    end\n'
            '  end\n'
            '  return objectsArray\n'
            'end\n'
            'return ensureAllItemsAreArrays(wf.vars.json.IDOC.ZCDF_HEAD.ZCDF_PACKAGES)'
        ),
        description=(
            "Рекурсивная проверка: если items — не массив (table без числовых ключей), "
            "обернуть в массив"
        ),
    ),

    TestCase(
        id="filter_array",
        name="Фильтрация элементов массива",
        prompt=(
            "Отфильтруй элементы из массива, чтобы включить только те, "
            "у которых есть значения в полях Discount или Markdown."
        ),
        context={
            "wf": {
                "vars": {
                    "parsedCsv": [
                        {"SKU": "A001", "Discount": "10%", "Markdown": ""},
                        {"SKU": "A002", "Discount": "", "Markdown": "5%"},
                        {"SKU": "A003", "Discount": None, "Markdown": None},
                        {"SKU": "A004", "Discount": "", "Markdown": ""},
                    ]
                }
            }
        },
        expected_code=(
            'local result = _utils.array.new()\n'
            'local items = wf.vars.parsedCsv\n'
            'for _, item in ipairs(items) do\n'
            '  if (item.Discount ~= "" and item.Discount ~= nil) '
            'or (item.Markdown ~= "" and item.Markdown ~= nil) then\n'
            '    table.insert(result, item)\n'
            '  end\n'
            'end\n'
            'return result'
        ),
        description=(
            "Фильтрация массива: оставить элементы, у которых Discount или "
            "Markdown не пустые и не nil"
        ),
    ),

    TestCase(
        id="add_squared",
        name="Дополнение существующего кода (квадрат числа)",
        prompt="Добавь переменную с квадратом числа",
        context=None,
        expected_code="local n = tonumber('5')\nreturn n * n",
        description="Создание переменной и вычисление квадрата числа",
    ),

    TestCase(
        id="convert_unix",
        name="Конвертация времени в unix-формат",
        prompt="Конвертируй время в переменной recallTime в unix-формат.",
        context={
            "wf": {
                "initVariables": {
                    "recallTime": "2023-10-15T15:30:00+00:00"
                }
            }
        },
        expected_code=(
            'local iso_time = wf.initVariables.recallTime\n'
            'local days_in_month = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31}\n'
            'if not iso_time or not iso_time:match("^%d%d%d%d%-%d%d%-%d%dT") then\n'
            '  return nil\n'
            'end\n'
            'local function is_leap_year(year)\n'
            '  return (year % 4 == 0 and year % 100 ~= 0) or (year % 400 == 0)\n'
            'end\n'
            'local function days_since_epoch(year, month, day)\n'
            '  local days = 0\n'
            '  for y = 1970, year - 1 do\n'
            '    days = days + (is_leap_year(y) and 366 or 365)\n'
            '  end\n'
            '  for m = 1, month - 1 do\n'
            '    days = days + days_in_month[m]\n'
            '    if m == 2 and is_leap_year(year) then\n'
            '      days = days + 1\n'
            '    end\n'
            '  end\n'
            '  days = days + (day - 1)\n'
            '  return days\n'
            'end\n'
            'local function parse_iso8601_to_epoch(iso_str)\n'
            '  if not iso_str then\n'
            '    error("Дата не задана (nil)")\n'
            '  end\n'
            '  local year, month, day, hour, min, sec, ms, offset_sign, offset_hour, offset_min =\n'
            '    iso_str:match("(%d+)-(%d+)-(%d+)T(%d+):(%d+):(%d+)%.(%d+)([+-])(%d+):(%d+)")\n'
            '  if not year then\n'
            '    year, month, day, hour, min, sec, offset_sign, offset_hour, offset_min =\n'
            '      iso_str:match("(%d+)-(%d+)-(%d+)T(%d+):(%d+):(%d+)([+-])(%d+):(%d+)")\n'
            '    ms = 0\n'
            '  end\n'
            '  if not year then\n'
            '    error("Невозможно разобрать дату: " .. tostring(iso_str))\n'
            '  end\n'
            '  year = tonumber(year)\n'
            '  month = tonumber(month)\n'
            '  day = tonumber(day)\n'
            '  hour = tonumber(hour)\n'
            '  min = tonumber(min)\n'
            '  sec = tonumber(sec)\n'
            '  ms = tonumber(ms) or 0\n'
            '  offset_hour = tonumber(offset_hour)\n'
            '  offset_min = tonumber(offset_min)\n'
            '  local total_days = days_since_epoch(year, month, day)\n'
            '  local total_seconds = total_days * 86400 + hour * 3600 + min * 60 + sec\n'
            '  local offset_seconds = offset_hour * 3600 + offset_min * 60\n'
            '  if offset_sign == "-" then\n'
            '    offset_seconds = -offset_seconds\n'
            '  end\n'
            '  return total_seconds - offset_seconds\n'
            'end\n'
            'local epoch_seconds = parse_iso8601_to_epoch(iso_time)\n'
            'return epoch_seconds'
        ),
        description=(
            "Ручной парсинг ISO 8601 строки в unix timestamp "
            "без использования os.time (недоступен в sandbox)"
        ),
    ),

    # ── Additional derived cases (9-12) ──────────────────────────────────────

    TestCase(
        id="sum_array",
        name="Сумма элементов массива",
        prompt="Посчитай сумму всех элементов массива numbers",
        context={
            "wf": {
                "vars": {
                    "numbers": [10, 20, 30, 40]
                }
            }
        },
        expected_code=(
            'local sum = 0\n'
            'for _, v in ipairs(wf.vars.numbers) do\n'
            '  sum = sum + v\n'
            'end\n'
            'return sum'
        ),
        description="Итерация по массиву чисел и подсчет суммы",
    ),

    TestCase(
        id="concat_strings",
        name="Конкатенация строк из массива",
        prompt="Объедини строки из массива words через пробел",
        context={
            "wf": {
                "vars": {
                    "words": ["hello", "world", "foo", "bar"]
                }
            }
        },
        expected_code=(
            'local result = ""\n'
            'for i, w in ipairs(wf.vars.words) do\n'
            '  if i > 1 then\n'
            '    result = result .. " "\n'
            '  end\n'
            '  result = result .. w\n'
            'end\n'
            'return result'
        ),
        description="Объединение строк через разделитель (пробел)",
    ),

    TestCase(
        id="find_max",
        name="Максимальный элемент массива",
        prompt="Найди максимальный элемент в массиве values",
        context={
            "wf": {
                "vars": {
                    "values": [5, 12, 3, 8, 25, 1]
                }
            }
        },
        expected_code=(
            'local max_val = wf.vars.values[1]\n'
            'for _, v in ipairs(wf.vars.values) do\n'
            '  if v > max_val then\n'
            '    max_val = v\n'
            '  end\n'
            'end\n'
            'return max_val'
        ),
        description="Поиск максимума линейным проходом по массиву",
    ),

    TestCase(
        id="nested_access",
        name="Доступ к вложенному полю объекта",
        prompt="Получи имя пользователя из вложенного объекта response",
        context={
            "wf": {
                "vars": {
                    "response": {
                        "data": {
                            "user": {
                                "name": "Ivan",
                                "email": "ivan@example.com",
                            }
                        }
                    }
                }
            }
        },
        expected_code='return wf.vars.response.data.user.name',
        description="Прямой доступ к вложенному полю через цепочку точечной нотации",
    ),

    # ── Расширенные сценарии (13–30): разнообразие паттернов LowCode ─────────

    TestCase(
        id="first_element",
        name="Первый элемент массива",
        prompt="Из списка emails верни первый элемент.",
        context={
            "wf": {
                "vars": {
                    "emails": [
                        "alpha@example.com",
                        "beta@example.com",
                    ]
                }
            }
        },
        expected_code="return wf.vars.emails[1]",
        description="Доступ к первому элементу Lua-массива (индекс с 1)",
    ),

    TestCase(
        id="init_variable_read",
        name="Чтение initVariables",
        prompt="Верни значение tenantId, переданное при запуске схемы.",
        context={
            "wf": {
                "initVariables": {
                    "tenantId": "acme-corp-01",
                }
            }
        },
        expected_code="return wf.initVariables.tenantId",
        description="Данные запуска через wf.initVariables, не wf.vars",
    ),

    TestCase(
        id="nil_coalesce",
        name="Значение по умолчанию (nil или пусто)",
        prompt=(
            "Если переменная title пустая или отсутствует, верни строку "
            "'(без названия)', иначе само значение title."
        ),
        context={
            "wf": {
                "vars": {
                    "title": None,
                }
            }
        },
        expected_code=(
            'local t = wf.vars.title\n'
            'if t == nil or t == "" then\n'
            '  return "(без названия)"\n'
            "end\n"
            "return t"
        ),
        description="Проверка nil и пустой строки (в Lua '' не срабатывает с or)",
    ),

    TestCase(
        id="count_matching",
        name="Подсчёт элементов по условию",
        prompt="Посчитай, сколько пользователей в списке users имеют active равным true.",
        context={
            "wf": {
                "vars": {
                    "users": [
                        {"id": 1, "active": True},
                        {"id": 2, "active": False},
                        {"id": 3, "active": True},
                        {"id": 4, "active": True},
                    ]
                }
            }
        },
        expected_code=(
            "local n = 0\n"
            "for _, u in ipairs(wf.vars.users) do\n"
            "  if u.active == true then\n"
            "    n = n + 1\n"
            "  end\n"
            "end\n"
            "return n"
        ),
        description="Цикл ipairs + счётчик по булевому полю объекта",
    ),

    TestCase(
        id="map_double",
        name="Преобразование массива (умножение)",
        prompt="Создай новый массив: каждый элемент nums умножь на 2.",
        context={
            "wf": {
                "vars": {
                    "nums": [1, 2, 3, 4],
                }
            }
        },
        expected_code=(
            "local out = _utils.array.new()\n"
            "for _, v in ipairs(wf.vars.nums) do\n"
            "  table.insert(out, v * 2)\n"
            "end\n"
            "return out"
        ),
        description="Новый массив через _utils.array.new и table.insert",
    ),

    TestCase(
        id="filter_positive",
        name="Фильтрация чисел по знаку",
        prompt="Оставь в новом массиве только положительные числа из values.",
        context={
            "wf": {
                "vars": {
                    "values": [-2, 5, 0, 10, -1],
                }
            }
        },
        expected_code=(
            "local out = _utils.array.new()\n"
            "for _, v in ipairs(wf.vars.values) do\n"
            "  if v > 0 then\n"
            "    table.insert(out, v)\n"
            "  end\n"
            "end\n"
            "return out"
        ),
        description="Фильтрация с условием v > 0",
    ),

    TestCase(
        id="min_element",
        name="Минимальный элемент массива",
        prompt="Найди минимальное число в массиве scores.",
        context={
            "wf": {
                "vars": {
                    "scores": [8, 3, 12, 3, 7],
                }
            }
        },
        expected_code=(
            "local m = wf.vars.scores[1]\n"
            "for _, v in ipairs(wf.vars.scores) do\n"
            "  if v < m then\n"
            "    m = v\n"
            "  end\n"
            "end\n"
            "return m"
        ),
        description="Линейный поиск минимума (симметрия с max)",
    ),

    TestCase(
        id="string_length",
        name="Длина строки",
        prompt="Верни длину строки token в символах.",
        context={
            "wf": {
                "vars": {
                    "token": "abc123",
                }
            }
        },
        expected_code="return #wf.vars.token",
        description="Оператор # для длины строки в Lua",
    ),

    TestCase(
        id="join_init_prefix",
        name="Конкатенация initVariables и vars",
        prompt="Склей префикс из переменной запуска prefix с полем orderId из wf.vars.",
        context={
            "wf": {
                "initVariables": {
                    "prefix": "ORD-",
                },
                "vars": {
                    "orderId": "9912",
                },
            }
        },
        expected_code='return wf.initVariables.prefix .. wf.vars.orderId',
        description="Соединение строк из initVariables и vars",
    ),

    TestCase(
        id="all_flags_true",
        name="Логическое И по флагам",
        prompt="Верни true только если все три флага a, b и c равны true.",
        context={
            "wf": {
                "vars": {
                    "a": True,
                    "b": True,
                    "c": True,
                }
            }
        },
        expected_code="return wf.vars.a and wf.vars.b and wf.vars.c",
        description="Составное условие с and",
    ),

    TestCase(
        id="any_flag_true",
        name="Логическое ИЛИ по флагам",
        prompt="Верни true, если хотя бы один из флагов p или q истинен.",
        context={
            "wf": {
                "vars": {
                    "p": False,
                    "q": True,
                }
            }
        },
        expected_code="return wf.vars.p or wf.vars.q",
        description="Составное условие с or",
    ),

    TestCase(
        id="sorted_keys",
        name="Список ключей таблицы по алфавиту",
        prompt=(
            "Собери все ключи верхнего уровня объекта config в массив "
            "и отсортируй по возрастанию."
        ),
        context={
            "wf": {
                "vars": {
                    "config": {
                        "z": 1,
                        "a": 2,
                        "m": 3,
                    }
                }
            }
        },
        expected_code=(
            "local keys = _utils.array.new()\n"
            "for k, _ in pairs(wf.vars.config) do\n"
            "  table.insert(keys, k)\n"
            "end\n"
            "table.sort(keys)\n"
            "return keys"
        ),
        description="pairs + table.sort для ключей ассоциативной таблицы",
    ),

    TestCase(
        id="trim_whitespace",
        name="Обрезка пробелов в строке",
        prompt="Убери ведущие и завершающие пробелы у строки s.",
        context={
            "wf": {
                "vars": {
                    "s": "  hello  ",
                }
            }
        },
        expected_code='return wf.vars.s:match("^%s*(.-)%s*$")',
        description="Обрезка через string.match с шаблоном",
    ),

    TestCase(
        id="tonumber_safe",
        name="Безопасное преобразование в число",
        prompt=(
            "Преобразуй qtyStr в число; если преобразование невозможно, верни 0."
        ),
        context={
            "wf": {
                "vars": {
                    "qtyStr": "42",
                }
            }
        },
        expected_code="local n = tonumber(wf.vars.qtyStr)\nreturn n or 0",
        description="tonumber с запасным значением через or",
    ),

    TestCase(
        id="even_check",
        name="Проверка чётности",
        prompt="Верни true, если число n чётное.",
        context={
            "wf": {
                "vars": {
                    "n": 44,
                }
            }
        },
        expected_code="return wf.vars.n % 2 == 0",
        description="Оператор % для чётности",
    ),

    TestCase(
        id="nth_element",
        name="Элемент по индексу",
        prompt="Верни третий элемент массива codes (индексация с единицы).",
        context={
            "wf": {
                "vars": {
                    "codes": ["X", "Y", "Z", "W"],
                }
            }
        },
        expected_code="return wf.vars.codes[3]",
        description="Фиксированный индекс в массиве",
    ),

    TestCase(
        id="sum_field",
        name="Сумма поля по массиву объектов",
        prompt="Посчитай сумму полей amount по всем элементам lines.",
        context={
            "wf": {
                "vars": {
                    "lines": [
                        {"amount": 100},
                        {"amount": 25},
                        {"amount": 50},
                    ]
                }
            }
        },
        expected_code=(
            "local s = 0\n"
            "for _, row in ipairs(wf.vars.lines) do\n"
            "  s = s + row.amount\n"
            "end\n"
            "return s"
        ),
        description="Агрегация по полю в списке объектов",
    ),

    TestCase(
        id="replace_chars",
        name="Замена подстроки",
        prompt="Замени в строке sku все дефисы на подчёркивания.",
        context={
            "wf": {
                "vars": {
                    "sku": "AB-CD-EF",
                }
            }
        },
        expected_code='return (string.gsub(wf.vars.sku, "-", "_"))',
        description="string.gsub для замены символов (берём первое возвращаемое значение)",
    ),
]
