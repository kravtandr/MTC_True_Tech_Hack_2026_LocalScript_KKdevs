"""
8 examples from the public dataset for ChromaDB seeding.
Each example: {id, prompt, code, description}
"""

EXAMPLES = [
    {
        "id": "ex_01_last_element",
        "prompt": "Из полученного списка email получи последний.",
        "context": '{"wf": {"vars": {"emails": ["user1@example.com", "user2@example.com", "user3@example.com"]}}}',
        "code": "return wf.vars.emails[#wf.vars.emails]",
        "description": "Get last element of array",
        "tags": ["array", "last", "index"],
    },
    {
        "id": "ex_02_counter",
        "prompt": "Увеличивай значение переменной try_count_n на каждой итерации",
        "context": '{"wf": {"vars": {"try_count_n": 3}}}',
        "code": "return wf.vars.try_count_n + 1",
        "description": "Increment counter variable",
        "tags": ["counter", "increment", "number"],
    },
    {
        "id": "ex_03_clear_fields",
        "prompt": "Для полученных данных из предыдущего REST запроса очисти значения переменных ID, ENTITY_ID, CALL",
        "context": '{"wf": {"vars": {"RESTbody": {"result": [{"ID": 123, "ENTITY_ID": 456, "CALL": "example_call_1", "OTHER_KEY_1": "value1"}]}}}}',
        "code": (
            "result = wf.vars.RESTbody.result\n"
            "for _, filteredEntry in pairs(result) do\n"
            "  for key, value in pairs(filteredEntry) do\n"
            '    if key ~= "ID" and key ~= "ENTITY_ID" and key ~= "CALL" then\n'
            "      filteredEntry[key] = nil\n"
            "    end\n"
            "  end\n"
            "end\n"
            "return result"
        ),
        "description": "Clear/keep only specific fields from array of objects",
        "tags": ["filter", "fields", "clear", "REST", "pairs"],
    },
    {
        "id": "ex_04_iso8601",
        "prompt": "Преобразуй время из формата YYYYMMDD и HHMMSS в строку в формате ISO 8601 с использованием Lua.",
        "context": '{"wf": {"vars": {"json": {"IDOC": {"ZCDF_HEAD": {"DATUM": "20231015", "TIME": "153000"}}}}}}',
        "code": (
            "DATUM = wf.vars.json.IDOC.ZCDF_HEAD.DATUM\n"
            "TIME = wf.vars.json.IDOC.ZCDF_HEAD.TIME\n"
            "local function safe_sub(str, start, finish)\n"
            '  local s = string.sub(str, start, math.min(finish, #str))\n'
            '  return s ~= "" and s or "00"\n'
            "end\n"
            "year = safe_sub(DATUM, 1, 4)\n"
            "month = safe_sub(DATUM, 5, 6)\n"
            "day = safe_sub(DATUM, 7, 8)\n"
            "hour = safe_sub(TIME, 1, 2)\n"
            "minute = safe_sub(TIME, 3, 4)\n"
            "second = safe_sub(TIME, 5, 6)\n"
            "iso_date = string.format(\n"
            "  '%s-%s-%sT%s:%s:%s.00000Z',\n"
            "  year, month, day,\n"
            "  hour, minute, second\n"
            ")\n"
            "return iso_date"
        ),
        "description": "Convert YYYYMMDD + HHMMSS to ISO 8601 datetime string",
        "tags": ["datetime", "ISO8601", "format", "string", "date"],
    },
    {
        "id": "ex_05_ensure_array",
        "prompt": "Как преобразовать структуру данных так, чтобы все элементы items в ZCDF_PACKAGES всегда были представлены в виде массивов, даже если они изначально не являются массивами",
        "context": '{"wf": {"vars": {"json": {"IDOC": {"ZCDF_HEAD": {"ZCDF_PACKAGES": [{"items": [{"sku": "A"}]}, {"items": {"sku": "C"}}]}}}}}}',
        "code": (
            'function ensureArray(t)\n'
            '  if type(t) ~= "table" then return {t} end\n'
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
            '  if type(objectsArray) ~= "table" then return objectsArray end\n'
            '  for _, obj in ipairs(objectsArray) do\n'
            '    if type(obj) == "table" and obj.items then\n'
            '      obj.items = ensureArray(obj.items)\n'
            '    end\n'
            '  end\n'
            '  return objectsArray\n'
            'end\n'
            'return ensureAllItemsAreArrays(wf.vars.json.IDOC.ZCDF_HEAD.ZCDF_PACKAGES)'
        ),
        "description": "Ensure nested items are always arrays",
        "tags": ["array", "type_check", "ensure", "nested", "table"],
    },
    {
        "id": "ex_06_filter_array",
        "prompt": "Отфильтруй элементы из массива, чтобы включить только те, у которых есть значения в полях Discount или Markdown.",
        "context": '{"wf": {"vars": {"parsedCsv": [{"SKU": "A001", "Discount": "10%", "Markdown": ""}, {"SKU": "A002", "Discount": "", "Markdown": "5%"}, {"SKU": "A003", "Discount": null, "Markdown": null}]}}}',
        "code": (
            "local result = _utils.array.new()\n"
            "local items = wf.vars.parsedCsv\n"
            "for _, item in ipairs(items) do\n"
            '  if (item.Discount ~= "" and item.Discount ~= nil) or (item.Markdown ~= "" and item.Markdown ~= nil) then\n'
            "    table.insert(result, item)\n"
            "  end\n"
            "end\n"
            "return result"
        ),
        "description": "Filter array elements by non-empty field values",
        "tags": ["filter", "array", "nil", "empty", "condition"],
    },
    {
        "id": "ex_07_extend_code",
        "prompt": "Добавь переменную с квадратом числа",
        "context": "{}",
        "code": "local n = tonumber('5')\nreturn n * n",
        "description": "Extend code with square of number variable",
        "tags": ["extend", "variable", "math", "square"],
    },
    {
        "id": "ex_08_unix_timestamp",
        "prompt": "Конвертируй время в переменной recallTime в unix-формат.",
        "context": '{"wf": {"initVariables": {"recallTime": "2023-10-15T15:30:00+00:00"}}}',
        "code": (
            "local iso_time = wf.initVariables.recallTime\n"
            "local days_in_month = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31}\n"
            'if not iso_time or not iso_time:match("^%d%d%d%d%-%d%d%-%d%dT") then\n'
            "  return nil\n"
            "end\n"
            "local function is_leap_year(year)\n"
            "  return (year % 4 == 0 and year % 100 ~= 0) or (year % 400 == 0)\n"
            "end\n"
            "local function days_since_epoch(year, month, day)\n"
            "  local days = 0\n"
            "  for y = 1970, year - 1 do\n"
            "    days = days + (is_leap_year(y) and 366 or 365)\n"
            "  end\n"
            "  for m = 1, month - 1 do\n"
            "    days = days + days_in_month[m]\n"
            "    if m == 2 and is_leap_year(year) then days = days + 1 end\n"
            "  end\n"
            "  return days + (day - 1)\n"
            "end\n"
            "local function parse_iso8601_to_epoch(iso_str)\n"
            '  if not iso_str then error("nil date") end\n'
            "  local year, month, day, hour, min, sec, ms, os, oh, om =\n"
            '    iso_str:match("(%d+)-(%d+)-(%d+)T(%d+):(%d+):(%d+)%.(%d+)([+-])(%d+):(%d+)")\n'
            "  if not year then\n"
            "    year, month, day, hour, min, sec, os, oh, om =\n"
            '      iso_str:match("(%d+)-(%d+)-(%d+)T(%d+):(%d+):(%d+)([+-])(%d+):(%d+)")\n'
            "    ms = 0\n"
            "  end\n"
            '  if not year then error("bad date: " .. tostring(iso_str)) end\n'
            "  year=tonumber(year); month=tonumber(month); day=tonumber(day)\n"
            "  hour=tonumber(hour); min=tonumber(min); sec=tonumber(sec)\n"
            "  oh=tonumber(oh); om=tonumber(om)\n"
            "  local total = days_since_epoch(year,month,day)*86400 + hour*3600 + min*60 + sec\n"
            "  local offset = oh*3600 + om*60\n"
            '  if os == "-" then offset = -offset end\n'
            "  return total - offset\n"
            "end\n"
            "return parse_iso8601_to_epoch(iso_time)"
        ),
        "description": "Convert ISO 8601 datetime string to Unix epoch seconds",
        "tags": ["unix", "timestamp", "epoch", "datetime", "ISO8601", "convert"],
    },
    {
        "id": "ex_09_first_element",
        "prompt": "Получи первый элемент из списка телефонов.",
        "context": '{"wf": {"vars": {"phones": ["+7 900 000-00-01", "+7 900 000-00-02"]}}}',
        "code": "return wf.vars.phones[1]",
        "description": "Get first element of array",
        "tags": ["array", "first", "index"],
    },
    {
        "id": "ex_10_array_length",
        "prompt": "Верни количество элементов в списке заявок.",
        "context": '{"wf": {"vars": {"requests": [{"id": 1}, {"id": 2}, {"id": 3}]}}}',
        "code": "return #wf.vars.requests",
        "description": "Get array length",
        "tags": ["array", "length", "count", "size"],
    },
    {
        "id": "ex_11_sum_array",
        "prompt": "Посчитай сумму всех чисел в массиве amounts.",
        "context": '{"wf": {"vars": {"amounts": [10, 20, 30, 40]}}}',
        "code": (
            "local total = 0\n"
            "for _, v in ipairs(wf.vars.amounts) do\n"
            "  total = total + (tonumber(v) or 0)\n"
            "end\n"
            "return total"
        ),
        "description": "Sum all elements of numeric array",
        "tags": ["sum", "array", "math", "total", "numeric"],
    },
    {
        "id": "ex_12_string_join",
        "prompt": "Объедини все элементы списка names через запятую в одну строку.",
        "context": '{"wf": {"vars": {"names": ["Иван", "Пётр", "Сергей"]}}}',
        "code": 'return table.concat(wf.vars.names, ", ")',
        "description": "Join array elements into a comma-separated string",
        "tags": ["join", "concat", "string", "array", "delimiter"],
    },
    {
        "id": "ex_13_null_coalesce",
        "prompt": "Верни значение переменной username, а если оно пустое — верни 'Гость'.",
        "context": '{"wf": {"vars": {"username": ""}}}',
        "code": 'return (wf.vars.username ~= nil and wf.vars.username ~= "") and wf.vars.username or "Гость"',
        "description": "Return variable or default value if nil or empty",
        "tags": ["default", "fallback", "nil", "empty", "coalesce"],
    },
    {
        "id": "ex_14_string_trim",
        "prompt": "Обрежь пробелы по краям строки в переменной input.",
        "context": '{"wf": {"vars": {"input": "  hello world  "}}}',
        "code": 'return (wf.vars.input):match("^%s*(.-)%s*$")',
        "description": "Trim leading and trailing whitespace",
        "tags": ["trim", "strip", "whitespace", "string", "clean"],
    },
    {
        "id": "ex_15_max_array",
        "prompt": "Найди максимальное значение среди чисел в массиве scores.",
        "context": '{"wf": {"vars": {"scores": [3, 7, 1, 9, 4]}}}',
        "code": (
            "local max_val = nil\n"
            "for _, v in ipairs(wf.vars.scores) do\n"
            "  local n = tonumber(v)\n"
            "  if n and (max_val == nil or n > max_val) then\n"
            "    max_val = n\n"
            "  end\n"
            "end\n"
            "return max_val"
        ),
        "description": "Find maximum value in numeric array",
        "tags": ["max", "maximum", "array", "math", "numeric"],
    },
    {
        "id": "ex_16_to_number",
        "prompt": "Преобразуй строку из переменной price_str в число.",
        "context": '{"wf": {"vars": {"price_str": "199.99"}}}',
        "code": "return tonumber(wf.vars.price_str)",
        "description": "Convert string variable to number",
        "tags": ["tonumber", "convert", "string", "number", "parse"],
    },
]
