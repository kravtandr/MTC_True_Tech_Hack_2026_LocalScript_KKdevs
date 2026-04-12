# Диаграммы LocalScript

Ниже собран комплект диаграмм для сдачи и презентации. Основа архитектуры взята из фактической реализации проекта: `docker-compose.yml`, `app/main.py`, `app/pipeline.py`, `app/agents/*`.

Если на платформу можно загрузить только один файл или одну диаграмму, для вашего проекта лучше использовать **C4 Component Diagram c акцентом на агентный пайплайн**. Это не нарушает нотацию C4: агенты можно показывать как `Component` внутри контейнера `Agent Pipeline`.

Используемые нотации:
- C4 Level 1: System Context
- C4 Level 2: Container
- C4 Level 3: Component
- Mermaid `sequenceDiagram` для ключевых сценариев

## Рекомендуемая диаграмма для загрузки

Это лучший вариант, если нужно сдать только одну диаграмму в нотации C4 и при этом показать именно суть решения: не просто наличие API и модели, а агентную оркестрацию.

```mermaid
C4Component
title LocalScript — Recommended Submission Diagram

Person(user, "Пользователь / жюри", "Формулирует задачу, передает контекст и получает готовый Lua-код")
System_Ext(lowcode, "LowCode-платформа", "Среда, в которую встраивается итоговый Lua-скрипт")
Container(tui, "Terminal UI", "Textual + Rich", "Терминальный интерфейс для локальной работы и демонстрации")
Container(api, "Application Server", "Python + FastAPI", "Точки входа /generate, /chat, /health и WebSocket /ws/pipeline")
Container(ollama, "LLM Runtime", "Ollama + qwen3.5:9b", "Полностью локальная open-source модель")
ContainerDb(kb, "Knowledge Base", "ChromaDB + all-MiniLM-L6-v2", "Примеры и self-learned решения для RAG")
Container(lua_tools, "Validation Toolchain", "lua + luac", "Синтаксическая и runtime-проверка Lua-кода")

Container_Boundary(pipeline, "Agent Pipeline") {
  Component(ctx, "Context Analyzer", "Deterministic analyzer", "Извлекает переменные и структуру из переданного JSON-контекста")
  Component(schema, "Schema Inferencer", "LLM-based inference", "Пытается восстановить wf.vars или wf.initVariables, если контекст не передан")
  Component(intent, "Intent Extractor", "LLM classifier", "Определяет тип операции, сложность и уверенность")
  Component(pattern, "Pattern Matcher", "Deterministic templates", "Проверяет быстрые шаблонные сценарии без генерации")
  Component(rag, "RAG Retriever", "ChromaDB retrieval", "Ищет похожие задачи и шаблоны в локальной базе знаний")
  Component(planner, "Planner", "LLM planner", "Строит план функций для сложных задач")
  Component(generator, "Code Generator", "LLM generator", "Генерирует Lua-код в simple или chunked режиме")
  Component(critic, "Critic", "LLM reviewer", "Ищет логические ошибки и возвращает замечания")
  Component(judge, "Final Judge", "LLM acceptance gate", "Подтверждает, что итоговый код соответствует запросу")
  Component(syntax, "Syntax Validator", "Rule checks + luac", "Проверяет доменные ограничения и синтаксис")
  Component(runtime, "Runtime Tester", "Lua harness", "Проверяет код на локальном тестовом окружении с wf stub")
  Component(refiner, "Refiner", "LLM repair", "Исправляет код по syntax или runtime ошибкам")
  Component(explain, "Explainability", "LLM explainer", "Формирует краткое объяснение результата")
}

Rel(user, tui, "Использует", "CLI")
Rel(user, api, "Может вызывать напрямую", "HTTP/JSON")
Rel(tui, api, "Отправляет запросы и получает статусы", "HTTP / WebSocket")
Rel(api, ctx, "Передает входной запрос")
Rel(ctx, schema, "Если контекст не передан")
Rel(schema, intent, "Передает восстановленную схему")
Rel(ctx, intent, "Передает var_map")
Rel(intent, pattern, "Передает тип задачи")
Rel(pattern, rag, "Если fast-path не найден")
Rel(rag, planner, "Для сложных задач")
Rel(rag, generator, "Передает пример или шаблон")
Rel(planner, generator, "Передает план генерации")
Rel(generator, critic, "Передает candidate code")
Rel(critic, generator, "Возвращает замечания на доработку")
Rel(generator, syntax, "Передает код на проверку")
Rel(syntax, runtime, "Если синтаксис валиден")
Rel(syntax, refiner, "Если найдены syntax errors")
Rel(runtime, refiner, "Если найдены runtime errors")
Rel(refiner, generator, "Возвращает исправленную версию")
Rel(runtime, judge, "Передает проверенный код")
Rel(judge, explain, "После принятия")

Rel(schema, ollama, "Schema inference", "Local HTTP API")
Rel(intent, ollama, "Intent extraction", "Local HTTP API")
Rel(planner, ollama, "Planning", "Local HTTP API")
Rel(generator, ollama, "Code generation", "Local HTTP API")
Rel(critic, ollama, "Code review", "Local HTTP API")
Rel(judge, ollama, "Acceptance decision", "Local HTTP API")
Rel(refiner, ollama, "Repair", "Local HTTP API")
Rel(explain, ollama, "Explanation", "Local HTTP API")
Rel(rag, kb, "Similarity search / learned examples")
Rel(syntax, lua_tools, "luac validation")
Rel(runtime, lua_tools, "lua harness execution")

Rel(api, lowcode, "Возвращает готовый Lua-код для встраивания", "Response artifact")
Rel(user, lowcode, "Использует сгенерированный скрипт", "Import / paste")
```

Почему это корректно по C4:
- `TUI`, `Application Server`, `LLM Runtime`, `Knowledge Base`, `Validation Toolchain` остаются контейнерами или внешними системами.
- ваши агенты показаны как `Component` внутри логического контейнера `Agent Pipeline`, что соответствует идее C4 Level 3.
- так диаграмма не ломает нотацию и одновременно показывает реальную интеллектуальную механику решения.

## 1. C4 Level 1 — System Context

```mermaid
C4Context
title LocalScript — System Context

Person(user, "Пользователь / жюри", "Формулирует задачу на естественном языке, передает контекст и получает готовый Lua-код")
System(localscript, "LocalScript", "Локальная агентская система генерации Lua-кода без внешних AI API")
System_Ext(lowcode, "LowCode-платформа", "Целевая среда выполнения и встраивания сгенерированного Lua-скрипта")

Rel(user, localscript, "Отправляет ТЗ, JSON-контекст и историю диалога; получает код, пояснение или уточняющий вопрос", "REST / WebSocket / UI")
Rel(localscript, lowcode, "Поставляет готовый Lua-скрипт для практического использования", "Текст ответа / артефакт")
Rel(user, lowcode, "Использует сгенерированный скрипт в рабочем процессе", "Импорт / вставка")
```

## 2. C4 Level 2 — Container

```mermaid
C4Container
title LocalScript — Container Diagram

Person(user, "Пользователь / жюри", "Работает через API или TUI")
System_Ext(lowcode, "LowCode-платформа", "Среда, где будет исполняться итоговый Lua-код")

System_Boundary(localscript, "LocalScript") {
  Container(tui, "Terminal UI", "Textual + Rich", "Локальный терминальный клиент для генерации и просмотра этапов")
  Container(app, "Application Server", "Python + FastAPI", "REST API /generate, /chat, /health, WebSocket /ws/pipeline, оркестрация пайплайна")
  Container(ollama, "LLM Runtime", "Ollama + qwen3.5:9b", "Локальный запуск open-source модели на GPU с фиксированными параметрами инференса")
  ContainerDb(kb, "Knowledge Base", "ChromaDB + all-MiniLM-L6-v2", "Публичные примеры и self-learned prompt/code пары для RAG")
}

Rel(user, tui, "Использует", "CLI")
Rel(user, app, "Может вызывать напрямую", "HTTP/JSON")
Rel(tui, app, "Отправляет запросы и получает поток событий", "HTTP + WebSocket")
Rel(app, ollama, "Выполняет генерацию, проверку и объяснение", "Local HTTP API")
Rel(app, kb, "Ищет похожие примеры и сохраняет удачные решения", "Embedded client")
Rel(app, lowcode, "Формирует Lua-код для дальнейшего исполнения", "Output artifact")
Rel(user, lowcode, "Встраивает результат в рабочий процесс", "Manual / import")
```

## 3. C4 Level 3 — Component

Диаграмма ниже декомпозирует контейнер `Application Server`.

```mermaid
C4Component
title LocalScript — Component Diagram for Application Server

Container(ollama, "Ollama Runtime", "Ollama + qwen3.5:9b", "Локальный LLM runtime")
ContainerDb(kb, "Knowledge Base", "ChromaDB", "Семантический поиск примеров и self-learning")
System_Ext(lua_toolchain, "Lua Toolchain", "Локальные luac и lua для синтаксической и runtime-проверки")

Container_Boundary(app_boundary, "Application Server (FastAPI)") {
  Component(api, "API Layer", "FastAPI endpoints + WebSocket", "Принимает запросы /generate и /chat, стримит pipeline events")
  Component(pipe, "Pipeline Orchestrator", "app/pipeline.py", "Управляет ветвлениями, fast-path, циклами критики, валидации и регенерации")
  Component(ctx, "Context Understanding", "Context Analyzer + Schema Inferencer", "Извлекает wf.vars и wf.initVariables, при необходимости инферит схему из текста")
  Component(retrieval, "Fast-Path Retrieval", "Pattern Matcher + RAG Retriever", "Пытается решить задачу без полной генерации через шаблон или похожий пример")
  Component(gen, "Generation Core", "Intent Extractor + Planner + Code Generator", "Определяет сложность, выбирает simple/chunked strategy и генерирует Lua")
  Component(review, "Quality Gate", "Critic + Final Judge", "Проверяет семантическое соответствие, логические ошибки и приемлемость результата")
  Component(validation, "Validation Layer", "Syntax Validator + Runtime Tester", "Проверяет доменные ограничения, синтаксис и выполнение на harness")
  Component(repair, "Repair Loop", "Refiner", "Исправляет код по syntax/runtime ошибкам")
  Component(output, "Response Builder", "Explainability + Formatter", "Формирует краткое пояснение и финальный JSON-ответ")
}

Rel(api, pipe, "Передает входной запрос")
Rel(pipe, ctx, "Анализирует контекст и переменные")
Rel(pipe, retrieval, "Пробует pattern/RAG fast-path")
Rel(pipe, gen, "Запускает генерацию при отсутствии fast-path")
Rel(pipe, review, "Проверяет candidate code")
Rel(pipe, validation, "Запускает синтаксическую и runtime-валидацию")
Rel(pipe, repair, "Передает код на исправление после ошибок")
Rel(pipe, output, "Формирует объяснение и ответ")

Rel(ctx, ollama, "Schema inference", "HTTP")
Rel(gen, ollama, "Intent extraction / planning / generation", "HTTP")
Rel(review, ollama, "Critic / template fit / final judge", "HTTP")
Rel(repair, ollama, "Refinement", "HTTP")
Rel(output, ollama, "Explanation", "HTTP")

Rel(retrieval, kb, "Query / add learned examples")
Rel(validation, lua_toolchain, "luac -p / lua harness")
```

## 4. Сценарная диаграмма — основной путь `/generate`

Эта диаграмма полезна для защиты, потому что показывает не только успешный happy path, но и ключевые ветвления, за которые обычно дают баллы: fast-path, LLM generation, critic, validator, retry loop.

```mermaid
sequenceDiagram
autonumber
actor U as Пользователь
participant API as FastAPI /generate
participant P as Pipeline
participant Ctx as Context Analyzer / Schema Inferencer
participant FP as Pattern + RAG
participant LLM as Ollama
participant QG as Critic / Final Judge
participant Val as Syntax + Runtime Validator
participant Ref as Refiner

U->>API: POST /generate {prompt, context?}
API->>P: run(prompt, context, chat_mode=false)
P->>Ctx: analyze context
Ctx-->>P: var_map / inferred schema
P->>LLM: extract intent
LLM-->>P: op_type, complexity, confidence
P->>FP: pattern match + retrieve similar examples

alt Детерминированный pattern hit
  FP-->>P: code from hardcoded pattern
  P->>QG: final judge
  QG->>LLM: validate semantic fit
  LLM-->>QG: accepted / rejected
else RAG template hit
  FP-->>P: code + similarity
  P->>QG: template fit gate
  QG->>LLM: check template semantic match
  LLM-->>QG: fits / not fits
else Полная генерация
  alt complex task
    P->>LLM: planner
    LLM-->>P: function plan
    P->>LLM: chunked generation by plan
    LLM-->>P: assembled Lua code
  else simple task
    P->>LLM: simple generation
    LLM-->>P: Lua code
  end
end

loop critic / validation / repair
  P->>QG: critic review
  QG->>LLM: review logic
  LLM-->>QG: issues / no issues
  opt critical issues
    P->>LLM: revise by critique
    LLM-->>P: revised code
  end

  P->>Val: syntax validation
  Val-->>P: valid / syntax error
  opt syntax error
    P->>Ref: refine by syntax error
    Ref->>LLM: repair request
    LLM-->>Ref: fixed code
    Ref-->>P: fixed code
  end

  P->>Val: runtime validation
  Val-->>P: passed / runtime error
  opt runtime error
    P->>Ref: refine by runtime stacktrace
    Ref->>LLM: repair request
    LLM-->>Ref: fixed code
    Ref-->>P: fixed code
  end
end

P->>QG: final judge
QG->>LLM: final semantic acceptance
LLM-->>QG: verdict
P->>LLM: explanation
LLM-->>P: one-line explanation
P-->>API: response {code, explanation, confidence, meta}
API-->>U: JSON response
```

## 5. Сценарная диаграмма — уточнение в `/chat`

Эта диаграмма хорошо показывает, что итеративность у вас есть не на словах, а в API-контракте и пайплайне.

```mermaid
sequenceDiagram
autonumber
actor U as Пользователь
participant API as FastAPI /chat
participant P as Pipeline
participant LLM as Ollama

U->>API: POST /chat {prompt, session_id, history?}
API->>P: run(prompt, history, chat_mode=true)
P->>LLM: extract intent
LLM-->>P: confidence < threshold
P->>LLM: generate clarification question
LLM-->>P: уточняющий вопрос
P-->>API: {clarification, code: null}
API-->>U: вопрос для уточнения

U->>API: POST /chat {prompt with answer, same session_id, history}
API->>P: run(prompt, history, chat_mode=true)
P->>LLM: generation / critique / explanation
LLM-->>P: final code
P-->>API: {code, explanation, source}
API-->>U: итоговый Lua-код
```

## 6. Как это лучше защищать на презентации

- `System Context` объясняет, что решение полностью локальное и не использует внешние AI API.
- `Container` показывает воспроизводимость: UI, FastAPI, Ollama и локальная KB работают как единый продукт.
- `Component` демонстрирует агентность не через абстракцию, а через конкретные quality gates и repair loop.
- Основная `sequenceDiagram` подтверждает, что у системы есть несколько стратегий ответа: deterministic pattern, RAG reuse и full generation.
- Диаграмма `/chat` закрывает критерий итеративности и уточняющих вопросов.

Если захотите, следующим сообщением я могу еще сделать короткую `presentation-ready` версию на 1 слайд: без перегруза, с подписями в стиле для жюри.
