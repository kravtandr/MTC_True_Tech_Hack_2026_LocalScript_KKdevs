# LocalScript — AI Agent for Lua Code Generation

Решение команды **KK Devs** (**KKdevs**) для хакатона [**МТС True Tech Hack 2026**](https://truetecharena.ru/contests/true-tech-hack2026#overview).

<p align="center">
  <a href="https://youtu.be/PvCbLn0GiEk" title="Демонстрация LocalScript">
    <img src="https://img.youtube.com/vi/PvCbLn0GiEk/maxresdefault.jpg" alt="Превью: демонстрация LocalScript на YouTube" width="720">
  </a>
</p>

<p align="center">
  <a href="https://youtu.be/PvCbLn0GiEk"><strong>Смотреть демонстрацию</strong></a>
  &nbsp;·&nbsp;
  <a href="docs/KKDevs_LocalScript.pdf"><strong>Презентация (PDF)</strong></a>
</p>

> 100% local · No external AI APIs · qwen3.5:9b via Ollama · 13-agent pipeline

## Quick Start (one command)

```bash
docker compose up --build
```

That's it. Docker Compose will:

1. Start Ollama with GPU passthrough
2. Pull `qwen3.5:9b` automatically (once — cached in a Docker volume)
3. Start the app only after the model is ready

After startup:

- **API**: `http://localhost:8080/generate`
- **Docs**: `http://localhost:8080/docs`
- **TUI**: `docker exec -it localscript-app python tui/app.py`

> **Requirements:** Docker + Docker Compose v2, NVIDIA GPU ≥ 8 GB VRAM, NVIDIA Container Toolkit (`nvidia-docker2`), Ollama ≥ 0.20.5 (same as `ollama/ollama:0.20.5` in `docker-compose.yml`).

## Model

The default setup assumes **`qwen3.5:9b` is pulled automatically** when you start the stack: the `model-puller` service in `docker-compose.yml` waits for the Ollama container, runs `ollama pull` against it, then the app starts. You normally do **not** need to pull the model by hand.

**Using Ollama on the host** (instead of the bundled Ollama service) requires **changing `docker-compose.yml`**: for example, stop using the `ollama` and `model-puller` services, set `OLLAMA_BASE_URL` on `app` to your host’s Ollama URL, and ensure `qwen3.5:9b` is already available there. Adjust ports, networks, and GPU settings to match your environment.

**Manual pull** (host Ollama, or to verify a local install):

```bash
ollama pull qwen3.5:9b
```

**Run parameters (as required by judges):**

```bash
ollama run qwen3.5:9b \
  --option num_ctx 4096 \
  --option num_predict 256 \
  --option num_batch 1
```

> The application fixes `num_ctx=4096`, `num_predict=256`, and `num_batch=1` per request via `ollama_client.py`.
> `parallel=1` is enforced server-side in Docker Compose via `OLLAMA_NUM_PARALLEL=1`.


| Parameter         | Value    | Description                                      |
| ----------------- | -------- | ------------------------------------------------ |
| `num_ctx`         | 4096     | Context window size                              |
| `num_predict`     | 256      | Max output tokens per call                       |
| `batch`           | 1        | Batch size                                       |
| `parallel`        | 1        | Enforced server-side via `OLLAMA_NUM_PARALLEL=1` |
| VRAM verification | required | Capture live with `nvidia-smi` on the target GPU |


## API

### POST /generate

```bash
curl -X POST http://localhost:8080/generate \
  -H "Content-Type: application/json" \
  -d '{
    "prompt": "Из полученного списка email получи последний.",
    "context": {"wf": {"vars": {"emails": ["a@b.com", "b@c.com"]}}}
  }'
```

**Response:**

```json
{
  "code": "lua{return wf.vars.emails[#wf.vars.emails]}lua",
  "explanation": "Возвращает последний элемент из списка email-адресов.",
  "confidence": 1.0,
  "source": "pattern",
  "meta": {"llm_calls": 3, "pattern": "last_element"}
}
```

### POST /chat

```bash
curl -X POST http://localhost:8080/chat \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Увеличь счётчик попыток", "session_id": "abc123"}'
```

### GET /health

```bash
curl http://localhost:8080/health
```

## Architecture (C4 — Component Level)

```
┌────────────────────────────────────────────────────────────────┐
│  LocalScript System                                            │
│  127.0.0.1:8080 (REST API) · 127.0.0.1:11434 (Ollama)          │
│                                                                │
│  ┌──────────┐  ┌────────────────────────────┐                  │
│  │ REST API │  │       Terminal UI (TUI)    │                  │
│  │ FastAPI  │  │       Textual + Rich       │                  │
│  └────┬─────┘  └────────────┬───────────────┘                  │
│       │                     │ HTTP / WebSocket                 │
│       └─────────────────────┘                                  │
│                              │                                 │
│                    ┌─────────▼──────────┐                      │
│                    │   Pipeline Engine  │                      │
│                    │   (pipeline.py)    │                      │
│                    └─────────┬──────────┘                      │
│                              │                                 │
│         ┌────────────────────┼────────────────────┐            │
│         ▼                    ▼                    ▼            │
│  ┌─────────────┐   ┌──────────────┐   ┌──────────────────┐     │
│  │  Knowledge  │   │  LLM Agents  │   │   Validators     │     │
│  │   Base      │   │  (Ollama)    │   │                  │     │
│  │             │   │              │   │  luac (syntax)   │     │
│  │ ChromaDB    │   │ qwen3.5:9b   │   │  lua (runtime)   │     │
│  │ all-MiniLM  │   │              │   │  domain rules    │     │
│  │ seed + KB   │   │              │   │                  │     │
│  └─────────────┘   └──────────────┘   └──────────────────┘     │
└────────────────────────────────────────────────────────────────┘
```

## Agent Pipeline (13 agents + feedback loop)

```
User Request
     │
     ▼
[0] Context Analyzer       ← Deterministic JSON parser → exact wf.vars paths
     │
     ▼ (no JSON context?)
[0b] Schema Inferencer ✦   ← LLM guesses wf.vars structure from text
     │
     ▼
[1] Intent Extractor       ← LLM → {op_type, complexity, confidence}
     │
     ▼
[PM] Pattern Matcher ══════════════════════╗
     │ (keyword miss)    (hit: hardcoded)  ▼
     │                    [FJ] Final Judge → Explainability ──▶ RETURN
     ▼
[2] RAG Retriever          ← ChromaDB + all-MiniLM-L6-v2 + self-learned
     │
     ├── similarity >= 0.90 ─▶ [Critic gate] ─▶ [FJ] Final Judge ─▶ Explainability ─▶ RETURN
     ├── confidence < 0.5 ──▶ [Clarification ✦]  (chat mode only)
     │                        user answers → enriched prompt → continue pipeline
     │
     ├── user reports error ─▶ [Refiner ✦] → Explainability
     │   "не работает", "ошибка: X"          real error → fix → return
     │
     ▼
[3] Planner                ← LLM → function list (complex tasks only)
     │
     ▼
[4] Code Generator         ← simple: 1 LLM call │ chunked: N × 256 tok
     │
     ▼
[5] Critic Debate ✦        ← LLM finds logical flaws → Generator revises
     │
     ▼
[6] Syntax Validator       ← luac -p + domain rules
     │
     ▼
[7] Runtime Tester ✦       ← lua interpreter + wf stub → semantic check
     │
     ├── fail → [Refiner] ← LLM + real stacktrace → loop (max 2 retries)
     │
     ▼
[8] Explainability ✦       ← LLM → 1 sentence RU explanation
     │
     ▼
[SL] Self-Learning ✦       ← optional, disabled by default in judge mode
     │                        can be enabled explicitly for demo / iterative use
     ▼
[9] Formatter              ← lua{...}lua wrap + JSON response

✦ = creative feature
```

## Generation Strategies for 256-token limit


| Strategy          | When                          | Typical behavior                                    | Quality   |
| ----------------- | ----------------------------- | --------------------------------------------------- | --------- |
| Hardcoded Pattern | Keyword match                 | cheapest path: intent → pattern → judge → explain   | Very high |
| RAG Template      | High semantic similarity      | reuse seed/learned template with critic + judge     | Very high |
| Error Correction  | User reports error in `/chat` | direct refiner path with explanation                | High      |
| Simple Generate   | Simple tasks                  | intent → generate → critic → validate → judge       | High      |
| Chunked Generate  | Complex tasks (>15 lines)     | planner + multi-call generation under 256-token cap | High      |
| Self-Learning     | Optional demo mode            | disabled by default in reproducible judge mode      | Optional  |


## Project Structure

```
localscript/
├── docker-compose.yml          # One-command startup
├── Dockerfile                  # Python 3.12 + lua5.4 + luac
├── requirements.txt
├── app/
│   ├── main.py                 # FastAPI: /generate /chat /health /ws/pipeline
│   ├── pipeline.py             # Orchestrator — routes through all agents
│   ├── agents/
│   │   ├── ollama_client.py    # Shared async Ollama HTTP client
│   │   ├── context_analyzer.py # Deterministic JSON context parser
│   │   ├── schema_inferencer.py# LLM → infer wf.vars without context ✦
│   │   ├── intent_extractor.py # LLM → {op_type, complexity, confidence}
│   │   ├── rag_retriever.py    # ChromaDB + embeddings + KB reset helpers
│   │   ├── clarification.py    # Generate clarifying question
│   │   ├── planner.py          # LLM → function signatures list
│   │   ├── code_generator.py   # Simple (1 call) + chunked (N calls)
│   │   ├── critic.py           # Generator↔Critic debate ✦
│   │   ├── syntax_validator.py # luac -p + domain rules
│   │   ├── runtime_tester.py   # lua interpreter + test harness ✦
│   │   ├── refiner.py          # Fix code with real error
│   │   ├── explainability.py   # RU explanation ✦
│   │   ├── self_learner.py     # Optional auto-learning ✦
│   │   └── formatter.py        # lua{...}lua wrap
│   ├── knowledge/
│   │   ├── hardcoded_patterns.py  # Deterministic template library
│   │   ├── examples.py            # Seed examples for ChromaDB
│   │   └── lua_constraints.py     # Domain rules + system prompt
└── tui/
    └── app.py                  # Terminal UI (Textual) ✦
```

## Demo Scenarios for Judges

### Scenario 1 — Pattern fast path

```bash
curl -X POST http://localhost:8080/generate \
  -d '{"prompt": "Из полученного списка email получи последний.",
       "context": {"wf": {"vars": {"emails": ["a@b.com", "b@c.com"]}}}}'
# → source: "pattern", llm_calls: 3, confidence: 1.0
```

### Scenario 2 — Optional self-learning demo

```bash
# Enable only if you explicitly want adaptive KB updates for a demo session:
# LOCALSCRIPT_AUTO_LEARN=1 docker compose up --build

# First call → generates code → adds to ChromaDB
curl -X POST http://localhost:8080/generate -d '{"prompt": "Найди максимум в списке чисел", "context": {"wf": {"vars": {"nums": [3,1,4,1,5]}}}}'
# Second call → likely reuses the stored example through RAG
curl -X POST http://localhost:8080/generate -d '{"prompt": "Найди максимум в списке чисел", "context": {"wf": {"vars": {"nums": [7,2,9]}}}}'
```

### Scenario 3 — Complex task: Critic Debate + Chunked Generation

```bash
curl -X POST http://localhost:8080/generate \
  -d '{"prompt": "Конвертируй время в переменной recallTime в unix-формат.",
       "context": {"wf": {"initVariables": {"recallTime": "2023-10-15T15:30:00+00:00"}}}}'
# → Planner → Chunked (3 calls) → Critic → Runtime Test → fixed code
```

### Scenario 4 — Schema Inferencer (no context)

```bash
curl -X POST http://localhost:8080/generate \
  -d '{"prompt": "Из полученного списка телефонов получи последний."}'
# → Schema Inferencer guesses wf.vars.phones → Pattern Match → code
```

### Scenario 5 — TUI (run after docker compose up)

```bash
python tui/app.py --server http://localhost:8080
```

Press `Ctrl+G` to generate. Watch agents light up in real time.

## Judge Mode & Reproducibility

The default `docker compose up --build` profile starts the system in a reproducible evaluation mode:

- `LOCALSCRIPT_AUTO_LEARN=0` — successful requests do not mutate the KB automatically
- `LOCALSCRIPT_RESET_LEARNED_ON_START=1` — any previously learned entries are removed on startup
- `/health` exposes both flags in the `settings` object
- `DELETE /kb/learned` can be called manually to reset the learned KB during a demo

If you want adaptive behavior for a live demo, enable it explicitly:

```bash
LOCALSCRIPT_AUTO_LEARN=1 LOCALSCRIPT_RESET_LEARNED_ON_START=0 docker compose up --build
```

Manual KB reset:

```bash
curl -X DELETE http://localhost:8080/kb/learned
```

## VRAM / No-Offload Verification

For jury recording, verify the resource constraint on the target machine during a live request:

```bash
watch -n 0.5 nvidia-smi
```

In parallel, keep the Ollama runtime visible:

```bash
docker exec localscript-ollama ollama ps
curl http://localhost:8080/health
```

The demo should show one loaded model, `parallel=1`, and GPU memory usage staying within the 8 GB limit on the target GPU.

## Clarification and multi-turn interaction

The `/generate` endpoint is stateless: it always returns code (or a best-effort
attempt), never interrupts with a question.

The `/chat` endpoint enables multi-turn conversation. When the agent's confidence
is low and no variable context is provided, it asks **one clarifying question in
Russian** before generating code. The client passes the full `history` array on
each call to maintain session context.

```bash
# Turn 1 — low confidence, clarification returned
curl -X POST http://localhost:8080/chat \
  -H "Content-Type: application/json" \
  -d '{"prompt": "Обработай данные", "session_id": "s1"}'
# → {"clarification": "В каком поле wf.vars хранятся данные?", "code": null}

# Turn 2 — user answers, code is generated
curl -X POST http://localhost:8080/chat \
  -H "Content-Type: application/json" \
  -d '{
    "prompt": "Данные в wf.vars.items, нужен последний элемент",
    "session_id": "s1",
    "history": [
      {"role": "user", "content": "Обработай данные"},
      {"role": "assistant", "content": "В каком поле wf.vars хранятся данные?"}
    ]
  }'
# → {"code": "return wf.vars.items[#wf.vars.items]", ...}
```

## Security & Privacy

- All processing happens locally — no data leaves your network
- No external AI API calls at runtime
- ChromaDB persisted in Docker volume — your data stays yours
- Judge mode starts from a clean learned-KB state for reproducibility
- Lua code executed in sandboxed subprocess with 5-second timeout

## Результаты автоматического тестирования

Ниже — сводки прогонов `test/run_tests.py` (single-shot и dialog, 1 прогон на кейс).

**Про OpenAI в тестах:** внешний API используется **только** в этих вспомогательных скриптах (`test/evaluator.py`) как **LLM-as-judge** — отдельная модель оценивает семантическую близость сгенерированного Lua к эталону и формирует балл/комментарий. Это не часть продукта: контейнер приложения и пайплайн генерации кода **никогда** не вызывают OpenAI или другие внешние AI API. Без ключа оценку можно отключить флагом `--skip-eval` (тогда проверяется только ответ API без LLM-судьи).

### Single-shot

```
================================================================================
ИТОГИ SINGLE-SHOT ТЕСТИРОВАНИЯ (1 прогон(ов) на кейс)
================================================================================
ID                   Статус       Ср.балл    Мин-Макс   Комментарий
--------------------------------------------------------------------------------
last_element         PASS         10.0/10    10/10      Сгенерированный код полностью эквивал...
counter              PASS         8.0/10     8/10       Код синтаксически корректен и по смыс...
clear_fields         PASS         10.0/10    10/10      Сгенерированный код полностью эквивал...
iso8601              PASS         10.0/10    10/10      Сгенерированный код полностью семанти...
ensure_array         PASS         10.0/10    10/10      Сгенерированный код полностью семанти...
filter_array         PASS         10.0/10    10/10      Сгенерированный код полностью эквивал...
add_squared          PASS         10.0/10    10/10      Сгенерированный код семантически экви...
convert_unix         PASS         10.0/10    10/10      Сгенерированный код семантически экви...
sum_array            PASS         9.0/10     9/10       Код семантически эквивалентен эталону...
concat_strings       PASS         9.0/10     9/10       Код семантически решает ту же задачу:...
find_max             PASS         8.0/10     8/10       Код синтаксически корректен, использу...
nested_access        PASS         10.0/10    10/10      Сгенерированный код семантически полн...
first_element        PASS         10.0/10    10/10      Сгенерированный код семантически экви...
init_variable_read   PASS         10.0/10    10/10      Код семантически эквивалентен эталону...
nil_coalesce         PASS         10.0/10    10/10      Сгенерированный код семантически экви...
count_matching       PASS         9.0/10     9/10       Код семантически эквивалентен эталону...
map_double           PASS         10.0/10    10/10      Код семантически эквивалентен эталону...
filter_positive      PASS         9.0/10     9/10       Код семантически эквивалентен эталону...
min_element          PASS         9.0/10     9/10       Код семантически решает ту же задачу:...
string_length        PASS         10.0/10    10/10      Сгенерированный код семантически экви...
join_init_prefix     PASS         9.0/10     9/10       Код семантически решает ту же задачу:...
all_flags_true       PASS         10.0/10    10/10      Сгенерированный код семантически полн...
any_flag_true        PASS         10.0/10    10/10      Код семантически полностью эквивалент...
sorted_keys          PASS         10.0/10    10/10      Код семантически эквивалентен эталону...
trim_whitespace      PASS         9.0/10     9/10       Код семантически эквивалентен эталону...
tonumber_safe        PASS         10.0/10    10/10      Сгенерированный код семантически экви...
even_check           PASS         10.0/10    10/10      Код семантически эквивалентен эталону...
nth_element          PASS         9.0/10     9/10       Код семантически решает ту же задачу:...
sum_field            PASS         9.0/10     9/10       Код семантически решает ту же задачу:...
replace_chars        PASS         9.0/10     9/10       Код семантически решает ту же задачу:...
--------------------------------------------------------------------------------
Всего: 30 | Стабильно пройдено: 30 | Провалено: 0
Средний балл: 9.5/10
================================================================================
```

## Requirements

- Docker + Docker Compose v2 (Linux, macOS, Windows)
- Ollama ≥ 0.20.5 (matches image tag `ollama/ollama:0.20.5` in `docker-compose.yml`; for a host-installed Ollama, use this version or newer)
- NVIDIA GPU with ≥ 8 GB VRAM (for Ollama)
- NVIDIA Container Toolkit (`nvidia-docker2`) — required only for `--profile ollama`
- For TUI: Python 3.10+ with `pip install textual rich websockets`

