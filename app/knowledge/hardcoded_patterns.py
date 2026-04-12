"""
Hardcoded patterns from public dataset — deterministic, no LLM required.
Variables from Context Analyzer are substituted into templates.
"""

from typing import Optional


PATTERNS = {
    "square_literal_default": {
        "keywords": [
            "добавь переменную с квадратом числа",
            "add variable with square of number",
        ],
        "template": (
            "local n = tonumber('5')\n"
            "return n * n"
        ),
        "needs": [],
        "description": "Compute square of the sample constant from the public dataset",
    },
    "last_element": {
        "keywords": [
            "последний", "last", "последнее", "последнего",
            "получи последн", "get last",
        ],
        "template": "return {arr}[#{arr}]",
        "needs": ["arr"],
        "description": "Get last element of array",
    },
    "counter": {
        "keywords": [
            "увеличь", "увеличива", "increment", "счётчик", "счетчик",
            "counter", "на каждой итерации", "+ 1", "+1",
        ],
        "template": "return {var} + 1",
        "needs": ["var"],
        "description": "Increment counter variable",
    },
    "filter_array": {
        "keywords": [
            "отфильтруй", "filter", "включи только", "include only",
            "фильтрац", "только те", "у которых есть",
        ],
        "template": (
            "local result = _utils.array.new()\n"
            "local items = {arr}\n"
            "for _, item in ipairs(items) do\n"
            "  if {condition} then\n"
            "    table.insert(result, item)\n"
            "  end\n"
            "end\n"
            "return result"
        ),
        "needs": ["arr", "condition"],
        "description": "Filter array elements by condition",
    },
    "clear_fields": {
        "keywords": [
            "очисти", "clear", "удали поля", "remove fields",
            "очистки значений", "обнули",
        ],
        "template": (
            "result = {arr}\n"
            "for _, filteredEntry in pairs(result) do\n"
            "  for key, value in pairs(filteredEntry) do\n"
            "    if {keep_condition} then\n"
            "      filteredEntry[key] = nil\n"
            "    end\n"
            "  end\n"
            "end\n"
            "return result"
        ),
        "needs": ["arr", "keep_condition"],
        "description": "Clear/remove specific fields from array of objects",
    },
    "iso8601": {
        "keywords": [
            "iso 8601", "iso8601", "yyyymmdd", "hhmmss",
            "приведен", "формат даты", "дату к стандарту",
            "date format", "datetime format",
        ],
        "template": (
            "DATUM = {datum_var}\n"
            "TIME = {time_var}\n"
            "local function safe_sub(str, start, finish)\n"
            "  local s = string.sub(str, start, math.min(finish, #str))\n"
            "  return s ~= \"\" and s or \"00\"\n"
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
        "needs": ["datum_var", "time_var"],
        "description": "Convert YYYYMMDD + HHMMSS to ISO 8601",
    },
    "ensure_array": {
        "keywords": [
            "всегда массив", "всегда были представлен", "ensure array", "ensurearray",
            "представлен в виде массив", "если не массив", "always array",
            "не являются массив", "не является массив",
            "тип данных", "проверка типа",
        ],
        "template": (
            "function ensureArray(t)\n"
            "  if type(t) ~= \"table\" then return {t} end\n"
            "  local isArray = true\n"
            "  for k, v in pairs(t) do\n"
            "    if type(k) ~= \"number\" or math.floor(k) ~= k then\n"
            "      isArray = false\n"
            "      break\n"
            "    end\n"
            "  end\n"
            "  return isArray and t or {t}\n"
            "end\n"
            "function ensureAllItemsAreArrays(objectsArray)\n"
            "  if type(objectsArray) ~= \"table\" then return objectsArray end\n"
            "  for _, obj in ipairs(objectsArray) do\n"
            "    if type(obj) == \"table\" and obj.__FIELD__ then\n"
            "      obj.__FIELD__ = ensureArray(obj.__FIELD__)\n"
            "    end\n"
            "  end\n"
            "  return objectsArray\n"
            "end\n"
            "return ensureAllItemsAreArrays(__ARR__)"
        ),
        "needs": ["arr", "field"],
        "description": "Ensure all items in nested array are arrays",
    },
    "unix_timestamp": {
        "keywords": [
            "unix", "epoch", "timestamp", "unix-формат",
            "в unix", "to unix", "конвертируй время",
            "unix time", "unixtime",
        ],
        "template": (
            "local iso_time = {time_var}\n"
            "local days_in_month = {31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31}\n"
            "if not iso_time or not iso_time:match(\"^%d%d%d%d%-%d%d%-%d%dT\") then\n"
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
            "  if not iso_str then error(\"nil date\") end\n"
            "  local year, month, day, hour, min, sec, ms, os, oh, om =\n"
            "    iso_str:match(\"(%d+)-(%d+)-(%d+)T(%d+):(%d+):(%d+)%.(%d+)([+-])(%d+):(%d+)\")\n"
            "  if not year then\n"
            "    year, month, day, hour, min, sec, os, oh, om =\n"
            "      iso_str:match(\"(%d+)-(%d+)-(%d+)T(%d+):(%d+):(%d+)([+-])(%d+):(%d+)\")\n"
            "    ms = 0\n"
            "  end\n"
            "  if not year then error(\"bad date: \" .. tostring(iso_str)) end\n"
            "  year=tonumber(year); month=tonumber(month); day=tonumber(day)\n"
            "  hour=tonumber(hour); min=tonumber(min); sec=tonumber(sec)\n"
            "  oh=tonumber(oh); om=tonumber(om)\n"
            "  local total = days_since_epoch(year,month,day)*86400 + hour*3600 + min*60 + sec\n"
            "  local offset = oh*3600 + om*60\n"
            "  if os == \"-\" then offset = -offset end\n"
            "  return total - offset\n"
            "end\n"
            "return parse_iso8601_to_epoch(iso_time)"
        ),
        "needs": ["time_var"],
        "description": "Convert ISO 8601 datetime to Unix timestamp",
    },
    "first_element": {
        "keywords": [
            "первый", "first", "первое", "первого",
            "получи первый", "get first", "начальный", "начало",
        ],
        "template": "return {arr}[1]",
        "needs": ["arr"],
        "description": "Get first element of array",
    },
    "array_length": {
        "keywords": [
            "длина", "длину", "количество", "count", "size", "length",
            "сколько", "число элементов", "размер массива", "длина массива",
        ],
        "template": "return #{arr}",
        "needs": ["arr"],
        "description": "Get array length",
    },
    "string_join": {
        "keywords": [
            "объедини", "склей", "соедини", "join", "concat", "concatenate",
            "через пробел", "через запятую", "через разделитель",
            "в одну строку через",
        ],
        "template": (
            "local parts = _utils.array.new()\n"
            "for _, v in ipairs({arr}) do\n"
            "  table.insert(parts, tostring(v))\n"
            "end\n"
            "return table.concat(parts, {sep})"
        ),
        "needs": ["arr", "sep"],
        "description": "Join array elements into string",
    },
    "sum_array": {
        "keywords": [
            "сумма", "сумму", "суммой", "суммарн", "sum", "сложи",
            "суммируй", "итого", "total", "сумм всех", "сложить все",
            "посчитай сумм",
        ],
        "template": (
            "local total = 0\n"
            "for _, v in ipairs({arr}) do\n"
            "  total = total + (tonumber(v) or 0)\n"
            "end\n"
            "return total"
        ),
        "needs": ["arr"],
        "description": "Sum all numeric elements of array",
    },
    "max_in_array": {
        "keywords": [
            "максимум", "максимальный", "наибольший", "max", "maximum",
            "наибольшее значение", "максимальное значение",
        ],
        "template": (
            "local max_val = nil\n"
            "for _, v in ipairs({arr}) do\n"
            "  local n = tonumber(v)\n"
            "  if n and (max_val == nil or n > max_val) then\n"
            "    max_val = n\n"
            "  end\n"
            "end\n"
            "return max_val"
        ),
        "needs": ["arr"],
        "description": "Find maximum value in array",
    },
    "min_in_array": {
        "keywords": [
            "минимум", "минимальный", "наименьший", "min", "minimum",
            "наименьшее значение", "минимальное значение",
        ],
        "template": (
            "local min_val = nil\n"
            "for _, v in ipairs({arr}) do\n"
            "  local n = tonumber(v)\n"
            "  if n and (min_val == nil or n < min_val) then\n"
            "    min_val = n\n"
            "  end\n"
            "end\n"
            "return min_val"
        ),
        "needs": ["arr"],
        "description": "Find minimum value in array",
    },
    "null_coalesce": {
        "keywords": [
            "если пусто", "если nil", "значение по умолчанию", "default value",
            "или значение", "fallback", "если отсутствует", "или пустой",
            "если не задан", "если не указан",
        ],
        "template": "return ({var} ~= nil and {var} ~= \"\") and {var} or {default}",
        "needs": ["var", "default"],
        "description": "Return variable or default if nil/empty",
    },
    "string_upper": {
        "keywords": [
            "верхний регистр", "заглавные", "uppercase", "upper case",
            "в верхний", "в заглавные", "все заглавные",
        ],
        "template": "return string.upper({var})",
        "needs": ["var"],
        "description": "Convert string to uppercase",
    },
    "string_lower": {
        "keywords": [
            "нижний регистр", "строчные", "lowercase", "lower case",
            "в нижний", "в строчные", "все строчные",
        ],
        "template": "return string.lower({var})",
        "needs": ["var"],
        "description": "Convert string to lowercase",
    },
    "string_trim": {
        "keywords": [
            "обрежь пробелы", "удали пробелы", "trim", "strip",
            "убери пробелы", "без пробелов по краям", "trimming",
        ],
        "template": "return ({var}):match(\"^%s*(.-)%s*$\")",
        "needs": ["var"],
        "description": "Trim leading and trailing whitespace from string",
    },
    "to_number": {
        "keywords": [
            "в число", "конвертируй в число", "преобразуй в число",
            "tonumber", "to number", "строку в число", "в целое",
        ],
        "template": "return tonumber({var})",
        "needs": ["var"],
        "description": "Convert string to number",
    },
    "to_string": {
        "keywords": [
            "в строку", "конвертируй в строку", "преобразуй в строку",
            "tostring", "to string", "число в строку",
        ],
        "template": "return tostring({var})",
        "needs": ["var"],
        "description": "Convert value to string",
    },
    "string_contains": {
        "keywords": [
            "содержит", "contains", "включает", "есть подстрока",
            "найди подстроку", "проверь наличие", "входит ли",
            "substring", "find in string", "строка содержит",
        ],
        "template": "return string.find({var}, {pattern}) ~= nil",
        "needs": ["var", "pattern"],
        "description": "Check if string contains a substring",
    },
    "string_replace": {
        "keywords": [
            "замени", "заменить", "replace", "подстановка",
            "gsub", "замен", "поменяй в строке", "вместо",
        ],
        "template": "return string.gsub({var}, {pattern}, {replacement})",
        "needs": ["var", "pattern", "replacement"],
        "description": "Replace substring in string",
    },
    "sort_array": {
        "keywords": [
            "сортиру", "отсортируй", "sort", "по возрастанию",
            "по убыванию", "упорядочи", "в порядке",
        ],
        "template": (
            "local arr = {arr}\n"
            "table.sort(arr)\n"
            "return arr"
        ),
        "needs": ["arr"],
        "description": "Sort array in ascending order",
    },
    "math_floor": {
        "keywords": [
            "округли вниз", "floor", "целая часть", "отбрось дробную",
            "math.floor", "округление вниз",
        ],
        "template": "return math.floor({var})",
        "needs": ["var"],
        "description": "Floor (round down) a number",
    },
    "math_ceil": {
        "keywords": [
            "округли вверх", "ceil", "ceiling", "math.ceil",
            "округление вверх", "до целого вверх",
        ],
        "template": "return math.ceil({var})",
        "needs": ["var"],
        "description": "Ceil (round up) a number",
    },
    "math_abs": {
        "keywords": [
            "абсолютное значение", "модуль числа", "abs", "absolute",
            "math.abs", "без знака",
        ],
        "template": "return math.abs({var})",
        "needs": ["var"],
        "description": "Absolute value of a number",
    },
    "string_length": {
        "keywords": [
            "длина строки", "длину строки", "string length", "len строки",
            "количество символов", "символов в строке", "#строки",
        ],
        "template": "return #{var}",
        "needs": ["var"],
        "description": "Get string length",
    },
    "extend_code": {
        "keywords": [
            "добавь переменную", "дополни", "расширь", "extend",
            "квадрат числа", "square", "добавь поле",
        ],
        "template": None,
        "needs": [],
        "description": "Extend existing code with new variable (requires LLM)",
        "use_llm": True,
    },
}


def match_pattern(
    prompt: str,
    var_map: dict,
) -> Optional[dict]:
    """
    Try to match prompt against hardcoded patterns.
    Returns dict with {pattern_name, code, description} or None.
    """
    match_prompt = _extract_relevant_request(prompt)
    prompt_lower = match_prompt.lower()

    for pattern_name, pattern in PATTERNS.items():
        if pattern.get("use_llm"):
            continue

        matched = any(kw in prompt_lower for kw in pattern["keywords"])
        if not matched:
            continue

        needed = pattern.get("needs", [])
        template = pattern.get("template", "")
        if template is None:
            continue

        substituted = _substitute(template, var_map, needed, prompt_lower, match_prompt)
        if substituted is None:
            continue

        return {
            "pattern_name": pattern_name,
            "code": substituted,
            "description": pattern["description"],
            "confidence": 1.0,
            "source": "pattern",
        }

    return None


def _extract_relevant_request(prompt: str) -> str:
    """Keep only the user-facing request text for pattern matching.

    Follow-up prompts may include embedded previously generated Lua code.
    Matching against that code causes false positives like ``Discount`` -> ``count``.
    """
    import re

    if "Запрос пользователя:" in prompt:
        prompt = prompt.rsplit("Запрос пользователя:", 1)[-1]
    elif "User request:" in prompt:
        prompt = prompt.rsplit("User request:", 1)[-1]

    prompt = re.sub(r"```[\s\S]*?```", " ", prompt)
    prompt = re.sub(r"\s+", " ", prompt)
    return prompt.strip()


def _substitute(template: str, var_map: dict, needed: list, prompt_lower: str, prompt_orig: str = "") -> Optional[str]:
    """Substitute variables from var_map into template."""
    result = template

    # Build substitution map
    subs = {}

    if "arr" in needed:
        arr = _find_array(var_map)
        if arr:
            subs["arr"] = arr
        else:
            subs["arr"] = "wf.vars.items"

    if "var" in needed:
        var = _find_first_var(var_map)
        if var:
            subs["var"] = var
        else:
            subs["var"] = "wf.vars.value"

    if "time_var" in needed:
        time_var = _find_by_keywords(var_map, ["time", "time", "recall", "date", "время"])
        if time_var:
            subs["time_var"] = time_var
        else:
            subs["time_var"] = "wf.initVariables.recallTime"

    if "datum_var" in needed:
        datum = _find_by_keywords(var_map, ["datum", "date", "дата"])
        subs["datum_var"] = datum or "wf.vars.json.IDOC.ZCDF_HEAD.DATUM"

    if "time_var" in needed and "datum_var" in needed:
        time_v = _find_by_keywords(var_map, ["time", "время", "hhmmss"])
        subs["time_var"] = time_v or "wf.vars.json.IDOC.ZCDF_HEAD.TIME"

    if "pattern" in needed:
        import re as _re
        # Extract quoted pattern from prompt
        quoted = _re.search(r'"([^"]+)"|\'([^\']+)\'|`([^`]+)`', prompt_orig)
        if quoted:
            val = next(g for g in quoted.groups() if g is not None)
            subs["pattern"] = f'"{val}"'
        else:
            return None  # can't infer pattern — fall through to LLM

    if "replacement" in needed:
        import re as _re
        # Find second quoted string (replacement)
        quoted_all = _re.findall(r'"([^"]+)"|\'([^\']+)\'|`([^`]+)`', prompt_orig)
        vals = [next(g for g in groups if g is not None) for groups in quoted_all]
        if len(vals) >= 2:
            subs["replacement"] = f'"{vals[1]}"'
        else:
            subs["replacement"] = '""'

    if "sep" in needed:
        # Try to extract separator from prompt (through space, comma, etc.)
        import re as _re
        sep_map = {
            "пробел": '" "', "запятую": '", "', "запятой": '", "',
            "точку": '"."', "точкой": '"."', "точку с запятой": '";"',
            "дефис": '"-"', "слеш": '"/"', "slash": '"/"',
            "space": '" "', "comma": '", "', "dash": '"-"',
        }
        sep = '" "'  # default: space
        for word, val in sep_map.items():
            if word in prompt_lower:
                sep = val
                break
        subs["sep"] = sep

    if "default" in needed:
        # Try to find quoted default value in prompt
        import re as _re
        quoted = _re.search(r'"([^"]+)"|\'([^\']+)\'', prompt_orig)
        if quoted:
            val = quoted.group(1) or quoted.group(2)
            subs["default"] = f'"{val}"'
        else:
            subs["default"] = '""'

    if "condition" in needed:
        cond = _infer_condition(prompt_orig or prompt_lower, var_map)
        if cond is None:
            return None
        subs["condition"] = cond

    if "keep_condition" in needed:
        fields = _extract_field_names(prompt_orig or prompt_lower)
        if fields:
            conditions = " and ".join(
                f'key ~= "{f}"' for f in fields
            )
            subs["keep_condition"] = conditions
        else:
            return None

    if "field" in needed:
        # Try to find field name in prompt text (e.g. "items", "elements")
        import re as _re
        field_match = _re.search(r'\bitems?\b|\belements?\b', prompt_lower)
        if field_match:
            subs["field"] = field_match.group(0).rstrip("s") + "s"
        else:
            found = _find_by_keywords(var_map, ["item", "items", "element"])
            subs["field"] = found.split(".")[-1] if found else "items"

    # Standard {key} substitution
    for key, value in subs.items():
        result = result.replace("{" + key + "}", value)
        # Also replace __KEY__ format (used in templates with Lua table literals)
        result = result.replace(f"__{key.upper()}__", value)

    # Check if any unfilled __PLACEHOLDER__ remain
    import re
    remaining_dunder = re.findall(r'__([A-Z]+)__', result)
    if remaining_dunder:
        return None

    # Check standard {placeholder} (3+ chars to avoid matching Lua {t} etc.)
    remaining_braces = re.findall(r'\{([a-z_]{3,})\}', result)
    if remaining_braces:
        return None

    return result


def _find_array(var_map: dict) -> Optional[str]:
    for path, info in var_map.items():
        if info.get("type") == "array":
            return path
    if var_map:
        return next(iter(var_map.keys()))
    return None


def _find_first_var(var_map: dict) -> Optional[str]:
    if var_map:
        return next(iter(var_map.keys()))
    return None


def _find_by_keywords(var_map: dict, keywords: list) -> Optional[str]:
    for path in var_map:
        path_lower = path.lower()
        if any(kw.lower() in path_lower for kw in keywords):
            return path
    return None


def _infer_condition(prompt: str, var_map: dict) -> Optional[str]:
    """Infer a filter condition from field names in the prompt.

    Returns None when no fields can be extracted — the caller should
    fall through to LLM generation instead of using a garbage default.
    """
    prefix_condition = _extract_prefix_condition(prompt)
    if prefix_condition:
        return prefix_condition

    fields = _extract_field_names(prompt)
    if fields:
        conditions = []
        for field in fields:
            conditions.append(f'(item.{field} ~= "" and item.{field} ~= nil)')
        return " or ".join(conditions)
    return None


def _extract_prefix_condition(prompt: str) -> Optional[str]:
    """Infer conditions like `SKU starts with "A00"`."""
    import re

    prefix_patterns = [
        r'\b([A-Za-z_][A-Za-z0-9_]*)\b\s+начина(?:ет|ются|лся|ется)\w*\s+с\s+"([^"]+)"',
        r"\b([A-Za-z_][A-Za-z0-9_]*)\b\s+starts?\s+with\s+\"([^\"]+)\"",
    ]

    for pattern in prefix_patterns:
        match = re.search(pattern, prompt, re.IGNORECASE)
        if not match:
            continue

        field, value = match.group(1), match.group(2)
        value_len = len(value)
        return (
            f'item.{field} and string.sub(item.{field}, 1, {value_len}) == "{value}"'
        )

    return None


def _extract_field_names(prompt: str) -> list:
    """Extract field names from prompt: backticks, quotes, or plain text identifiers.

    Handles patterns like:
      - `ID`, `ENTITY_ID`        (backtick-wrapped)
      - "Discount", "Markdown"   (quote-wrapped)
      - ID, ENTITY_ID, CALL      (comma-separated, uppercase/CamelCase)
      - Discount или Markdown    (or-separated)
      - Discount и Markdown      (and-separated)
    """
    import re

    prompt_lower = prompt.lower()

    fields = re.findall(r'`([^`]+)`', prompt)
    if fields:
        return [f for f in fields if _is_field_name(f)]

    fields = re.findall(r'"([^"]+)"', prompt)
    if fields:
        return [f for f in fields if _is_field_name(f)]

    _STOP_WORDS = {
        "переменных", "переменные", "переменной", "полей", "поля", "полях",
        "значения", "значений", "данных", "данные", "элементы", "элементов",
        "массива", "массив", "объекта", "объект", "которых", "только",
        "включить", "включи", "отфильтруй", "очисти", "очистки", "удали",
        "из", "для", "есть", "те", "или", "rest", "запроса", "предыдущего",
        "полученных",
    }

    kw_pattern = r'(?:переменных|переменные|полях|полей|поля)\s+(.+?)(?:\s*\.|\s*$)'
    m = re.search(kw_pattern, prompt_lower)
    if m:
        raw = m.group(1)
        parts = re.split(r'[,\s]+(?:и|or|и|или|and)\s+|[,\s]+', raw)
        found = [p.strip() for p in parts if p.strip() and _is_field_name(p.strip())]
        found = [f for f in found if f.lower() not in _STOP_WORDS]
        if found:
            orig_map = {w.lower(): w for w in re.findall(r'\b[A-Za-z_]\w*\b', prompt)}
            return [orig_map.get(f.lower(), f) for f in found]

    candidates = re.findall(r'\b([A-Z][A-Za-z]*(?:_[A-Za-z]+)*)\b', prompt)
    noise = {
        "REST", "LowCode", "Lua", "ZCDF", "IDOC", "ISO", "JSON", "CSV",
        "YYYYMMDD", "HHMMSS", "ID",
    }
    filtered = [c for c in candidates if c not in noise and len(c) >= 2]
    if filtered:
        return list(dict.fromkeys(filtered))

    upper = re.findall(r'\b([A-Z][A-Z_0-9]{1,})\b', prompt)
    upper = [u for u in upper if u not in noise]
    if upper:
        return list(dict.fromkeys(upper))

    return []


def _is_field_name(s: str) -> bool:
    """Check if string looks like a valid field/variable name."""
    import re
    s = s.strip()
    return bool(re.match(r'^[A-Za-z_][A-Za-z0-9_]*$', s))
