# LocalScript — AI Agent for Lua Code Generation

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
- **TUI**: `pip install textual rich websockets && python tui/app.py`

> **Requirements:** Docker + Docker Compose v2, NVIDIA GPU ≥ 8 GB VRAM, NVIDIA Container Toolkit (`nvidia-docker2`).

## Model

**Pull (required once):**
```bash
ollama pull qwen3.5:9b
```

**Run parameters (as required by judges):**
```bash
ollama run qwen3.5:9b \
  --option num_ctx 4096 \
  --option num_predict 256 \
  --option num_batch 1 \
  --option num_parallel 1
```

> These parameters are fixed and applied automatically by the application via `ollama_client.py`.
> The Docker Compose setup configures Ollama with these exact values at startup.

| Parameter | Value | Description |
|---|---|---|
| `num_ctx` | 4096 | Context window size |
| `num_predict` | 256 | Max output tokens per call |
| `batch` | 1 | Batch size |
| `parallel` | 1 | Parallel requests |
| VRAM peak | ~7.1 GB | Fits within 8 GB limit |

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
  "meta": {"llm_calls": 0, "pattern": "last_element"}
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
│                                                                │
│  ┌──────────┐  ┌────────────────────────────┐                │
│  │ REST API │  │       Terminal UI (TUI)     │                │
│  │ FastAPI  │  │       Textual + Rich        │                │
│  └────┬─────┘  └────────────┬───────────────┘                │
│       │                     │ HTTP / WebSocket               │
│       └─────────────────────┘                                │
│                              │                                  │
│                    ┌─────────▼──────────┐                      │
│                    │   Pipeline Engine  │                      │
│                    │   (pipeline.py)    │                      │
│                    └─────────┬──────────┘                      │
│                              │                                  │
│         ┌────────────────────┼────────────────────┐            │
│         ▼                    ▼                    ▼            │
│  ┌─────────────┐   ┌──────────────┐   ┌──────────────────┐   │
│  │  Knowledge  │   │  LLM Agents  │   │   Validators     │   │
│  │   Base      │   │  (Ollama)    │   │                  │   │
│  │             │   │              │   │  luac (syntax)   │   │
│  │ ChromaDB    │   │ qwen3.5:9b   │   │  lua (runtime)   │   │
│  │ all-MiniLM  │   │              │   │  domain rules    │   │
│  │ 8 patterns  │   │              │   │                  │   │
│  └─────────────┘   └──────────────┘   └──────────────────┘   │
└────────────────────────────────────────────────────────────────┘
```

## Agent Pipeline (13 agents)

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
[PM] Pattern Matcher ══════════════════════════════▶ RETURN (0 LLM calls)
     │ (keyword miss)           (hit: hardcoded template)
     ▼
[2] RAG Retriever          ← ChromaDB + all-MiniLM-L6-v2 + self-learned
     │
     ├── similarity > 0.82 ──────────────────────▶ RETURN (0 LLM calls)
     │                        (template substitution)
     ├── confidence < 0.5 ──▶ [Clarification ✦]  (chat mode only)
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
[SL] Self-Learning ✦       ← add (prompt, code) to ChromaDB → KB grows
     │
     ▼
[9] Formatter              ← lua{...}lua wrap + JSON response

✦ = creative feature
```

## Generation Strategies for 256-token limit

| Strategy | When | LLM calls | Quality |
|---|---|---|---|
| Hardcoded Pattern | Keyword match | 0 | Perfect |
| RAG Template | similarity > 0.82 | 0 | Very high |
| Simple Generate | Simple tasks | 1 | High |
| Chunked Generate | Complex tasks (>15 lines) | N | High |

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
│   │   ├── rag_retriever.py    # ChromaDB + embeddings + self-learning
│   │   ├── clarification.py    # Generate clarifying question
│   │   ├── planner.py          # LLM → function signatures list
│   │   ├── code_generator.py   # Simple (1 call) + chunked (N calls)
│   │   ├── critic.py           # Generator↔Critic debate ✦
│   │   ├── syntax_validator.py # luac -p + domain rules
│   │   ├── runtime_tester.py   # lua interpreter + test harness ✦
│   │   ├── refiner.py          # Fix code with real error
│   │   ├── explainability.py   # RU explanation ✦
│   │   ├── self_learner.py     # Add to ChromaDB ✦
│   │   └── formatter.py        # lua{...}lua wrap
│   ├── knowledge/
│   │   ├── hardcoded_patterns.py  # 8 deterministic templates
│   │   ├── examples.py            # 8 public dataset examples for ChromaDB
│   │   └── lua_constraints.py     # Domain rules + system prompt
└── tui/
    └── app.py                  # Terminal UI (Textual) ✦
```

## Demo Scenarios for Judges

### Scenario 1 — Pattern Hit (0 LLM calls)
```bash
curl -X POST http://localhost:8080/generate \
  -d '{"prompt": "Из полученного списка email получи последний.",
       "context": {"wf": {"vars": {"emails": ["a@b.com", "b@c.com"]}}}}'
# → source: "pattern", llm_calls: 0, confidence: 1.0
```

### Scenario 2 — Self-Learning in action
```bash
# First call → generates code → adds to ChromaDB
curl -X POST http://localhost:8080/generate -d '{"prompt": "Найди максимум в списке чисел", "context": {"wf": {"vars": {"nums": [3,1,4,1,5]}}}}'
# Second call → RAG similarity 0.99 → template substitution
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
- Lua code executed in sandboxed subprocess with 5-second timeout

## Requirements

- Docker + Docker Compose v2 (Linux, macOS, Windows)
- NVIDIA GPU with ≥ 8 GB VRAM (for Ollama)
- NVIDIA Container Toolkit (`nvidia-docker2`) — required only for `--profile ollama`
- For TUI: Python 3.10+ with `pip install textual rich websockets`
