workspace "LocalScript" "C4-модель, построенная по текущей реализации LocalScript" {

    model {
        user = person "User" "Использует систему через REST API или опциональный терминальный интерфейс."

        localscript = softwareSystem "LocalScript" "Локальная AI-система, генерирующая Lua-код для LowCode-платформы." {
            tags "Software System"

            app = container "Application Server" "Сервис FastAPI, который открывает /generate, /chat, /health, /kb/* и /ws/pipeline, прогревает Ollama при старте, инициализирует базу знаний и оркестрирует весь пайплайн." "Python + FastAPI" {
                tags "API"

                apiLayer = component "API Layer" "HTTP-эндпоинты и WebSocket-стриминг, реализованные в app/main.py." "FastAPI"
                pipeline = component "Pipeline Orchestrator" "Центральный контроллер потока в app/pipeline.py. Управляет обычной генерацией, уточнениями, follow-up правками, исправлением пользовательских ошибок, разговорными shortcut-ветками, циклами валидации и повторными прогонами judge." "Python"
                contextAnalyzer = component "Context Analyzer" "Детерминированно извлекает wf.vars и wf.initVariables из явного JSON-контекста или JSON, встроенного в prompt." "Python"
                schemaInferencer = component "Schema Inferencer" "Восстанавливает недостающую структуру переменных только тогда, когда явный контекст отсутствует." "Python + Ollama"
                intentExtractor = component "Intent Extractor" "Классифицирует тип операции, сложность и уверенность." "Python + Ollama"
                patternMatcher = component "Pattern Matcher" "Применяет детерминированные шаблоны из app/knowledge/hardcoded_patterns.py." "Python"
                ragRetriever = component "RAG Retriever" "Ищет похожие seed и learned примеры через локальное хранилище на базе ChromaDB." "Python + ChromaDB PersistentClient"
                clarification = component "Clarification" "Задает один точечный уточняющий вопрос в режиме /chat, когда уверенность низкая и контекст отсутствует." "Python + Ollama"
                planner = component "Planner" "Строит короткий план функций для сложных задач перед chunked-генерацией." "Python + Ollama"
                codeGenerator = component "Code Generator" "Генерирует Lua в simple или chunked режиме и может стримить токены через WebSocket." "Python + Ollama"
                critic = component "Critic" "Проверяет сгенерированный код, выполняет template-fit проверки и запрашивает доработки, если остаются критические проблемы." "Python + Ollama"
                syntaxValidator = component "Syntax Validator" "Применяет проверки доменных правил и синтаксическую валидацию через luac -p." "Python + luac subprocess"
                runtimeTester = component "Runtime Tester" "Запускает Lua с wf stub, когда доступен реальный JSON-контекст; иначе runtime-шаг пропускается." "Python + lua subprocess"
                refiner = component "Refiner" "Исправляет код после syntax или runtime ошибок, обрабатывает прямые сообщения пользователя об ошибках и обновляет ранее сгенерированный код по follow-up запросам." "Python + Ollama"
                finalJudge = component "Final Judge" "Финальный семантический gate, который может отклонить кандидат и запустить регенерацию." "Python + Ollama"
                selfLearner = component "Self Learner" "Опционально сохраняет успешные пары prompt/code, когда включен LOCALSCRIPT_AUTO_LEARN." "Python"
                explainability = component "Explainability" "Формирует короткое русскоязычное объяснение для принятого результата." "Python + Ollama"
                formatter = component "Formatter" "Оборачивает чистый Lua в lua{...}lua и собирает payload API-ответа." "Python"
            }

            tui = container "TUI Client" "Опциональный терминальный клиент из tui/app.py. Может запускаться на хосте или через docker exec и показывает стадии пайплайна в реальном времени." "Python + Textual + Rich" {
                tags "UI"
            }

            kb = container "Knowledge Base" "Встроенное персистентное векторное хранилище для RAG и опционального self-learning. Использует /data/chroma и не является отдельным сервисом в docker-compose." "ChromaDB PersistentClient + all-MiniLM-L6-v2" {
                tags "Database"
            }
        }

        ollama = softwareSystem "Ollama Runtime" "Локальный runtime инференса, который отдает qwen3.5:9b приложению по HTTP." {
            tags "External System"
        }

        user -> tui "Использует опциональный терминальный UI"
        user -> app "Вызывает REST API напрямую"
        tui -> app "Отправляет HTTP-запросы и получает события пайплайна по WebSocket"

        app -> kb "Читает seed и learned примеры, сохраняет ручные и автоматически выученные записи"
        app -> ollama "Выполняет warmup, health-check и локальный LLM-инференс"

        apiLayer -> pipeline "Нормализует payload запроса и запускает пайплайн"
        apiLayer -> kb "Обслуживает эндпоинты /kb/stats, /kb/save и /kb/learned"
        apiLayer -> ollama "Выполняет startup warmup и проверки для /health"

        pipeline -> contextAnalyzer "Читает явный или встроенный JSON-контекст"
        pipeline -> schemaInferencer "Переходит к нему, когда явного контекста нет"
        pipeline -> intentExtractor "Определяет тип задачи и сложность"
        pipeline -> patternMatcher "Пробует детерминированный fast path"
        pipeline -> ragRetriever "Ищет похожие примеры и шаблоны"
        pipeline -> clarification "Запрашивает уточняющий вопрос в chat-режиме при необходимости"
        pipeline -> planner "Планирует сложную генерацию"
        pipeline -> codeGenerator "Генерирует или регенерирует Lua-код"
        pipeline -> critic "Запускает логическую проверку и template-fit проверки"
        pipeline -> syntaxValidator "Проверяет доменные правила и синтаксис"
        pipeline -> runtimeTester "Запускает Lua harness, когда контекст доступен"
        pipeline -> refiner "Исправляет syntax/runtime ошибки и обновляет код по follow-up запросам"
        pipeline -> finalJudge "Принимает или отклоняет кандидатный результат"
        pipeline -> selfLearner "Сохраняет успешные генерации, если функция включена"
        pipeline -> explainability "Строит однофразовое объяснение для принятого кода"
        pipeline -> formatter "Собирает финальный payload ответа"

        schemaInferencer -> ollama "Инференс схемы"
        intentExtractor -> ollama "Структурированное извлечение интента"
        clarification -> ollama "Генерация вопроса"
        planner -> ollama "Планирование"
        codeGenerator -> ollama "Генерация кода"
        critic -> ollama "Проверка и template-fit анализ"
        refiner -> ollama "Исправление и follow-up редактирование"
        finalJudge -> ollama "Финальное решение о принятии"
        explainability -> ollama "Генерация объяснения"

        ragRetriever -> kb "Извлекает похожие примеры"
        selfLearner -> kb "Добавляет learned-примеры"
    }

    views {
        systemContext localscript "SystemContext" {
            include *
            autoLayout lr
        }

        container localscript "Containers" {
            include *
            autoLayout lr
        }

        component app "ApplicationComponents" {
            include *
            autoLayout tb
        }

        styles {
            element "Person" {
                shape Person
                background #08427b
                color #ffffff
            }

            element "Software System" {
                background #1168bd
                color #ffffff
            }

            element "External System" {
                background #999999
                color #ffffff
            }

            element "Container" {
                background #438dd5
                color #ffffff
            }

            element "API" {
                background #2d7dd2
                color #ffffff
            }

            element "UI" {
                background #4f6d7a
                color #ffffff
            }

            element "Database" {
                background #2e8b57
                color #ffffff
                shape Cylinder
            }

            element "Component" {
                background #85bbf0
                color #000000
            }

            relationship "Relationship" {
                color #707070
                thickness 2
            }
        }
    }
}
