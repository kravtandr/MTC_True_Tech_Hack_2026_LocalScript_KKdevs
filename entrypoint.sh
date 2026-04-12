#!/bin/sh
# entrypoint.sh — wait for Ollama + model, start server, print ready banner.
set -e

OLLAMA_URL="${OLLAMA_BASE_URL:-http://ollama:11434}"
OLLAMA_MODEL="${OLLAMA_MODEL:-qwen3.5:9b}"
MODEL_NAME=$(echo "$OLLAMA_MODEL" | cut -d: -f1)
MAX_WAIT=600
WAITED=0

# ── ANSI colours (printf-safe, no echo -e) ────────────────────────────────────
GRN='\033[0;32m'
YLW='\033[1;33m'
CYN='\033[0;36m'
RED='\033[0;31m'
BLD='\033[1m'
RST='\033[0m'

step() { printf "${CYN}[localscript]${RST} %s\n" "$*"; }
ok()   { printf "${GRN}[localscript]${RST} %s\n" "$*"; }
warn() { printf "${YLW}[localscript]${RST} %s\n" "$*"; }
err()  { printf "${RED}[localscript] ERROR:${RST} %s\n" "$*" >&2; }

# ── Wait for Ollama API ───────────────────────────────────────────────────────
step "Waiting for Ollama at ${OLLAMA_URL} ..."
until curl -sf "${OLLAMA_URL}/api/tags" > /dev/null 2>&1; do
  if [ "$WAITED" -ge "$MAX_WAIT" ]; then
    err "Ollama not reachable after ${MAX_WAIT}s — aborting."
    exit 1
  fi
  warn "  Ollama not ready yet (${WAITED}s elapsed) ..."
  sleep 5
  WAITED=$((WAITED + 5))
done
ok "Ollama is up."

# ── Wait for model ────────────────────────────────────────────────────────────
step "Checking model '${OLLAMA_MODEL}' ..."
until curl -sf "${OLLAMA_URL}/api/tags" | grep -q "$MODEL_NAME"; do
  if [ "$WAITED" -ge "$MAX_WAIT" ]; then
    err "Model ${OLLAMA_MODEL} not found after ${MAX_WAIT}s — aborting."
    exit 1
  fi
  warn "  Model not available yet (${WAITED}s elapsed) ..."
  sleep 5
  WAITED=$((WAITED + 5))
done
ok "Model '${OLLAMA_MODEL}' is ready."

# ── Start uvicorn in background ───────────────────────────────────────────────
step "Starting LocalScript server ..."
uvicorn app.main:app --host 0.0.0.0 --port 8080 --log-level warning &
UVICORN_PID=$!

# ── Wait for /health to respond ───────────────────────────────────────────────
APP_WAITED=0
APP_MAX=120
until curl -sf "http://localhost:8080/health" > /dev/null 2>&1; do
  if [ "$APP_WAITED" -ge "$APP_MAX" ]; then
    warn "Server took over ${APP_MAX}s to respond — check logs above."
    break
  fi
  sleep 2
  APP_WAITED=$((APP_WAITED + 2))
done

# ── Ready banner ──────────────────────────────────────────────────────────────
#  Inner width = 73 display chars (between ║ and ║)
#  Total line  = "  ║" + 73 + "║" = 77 display chars
printf '\n'
printf "${GRN}${BLD}  ╔═════════════════════════════════════════════════════════════════════════╗${RST}\n"
printf "${GRN}${BLD}  ║                  LocalScript  —  Lua AI Code Agent                      ║${RST}\n"
printf "${GRN}${BLD}  ╠═════════════════════════════════════════════════════════════════════════╣${RST}\n"
printf "${GRN}${BLD}  ║  Model   :  %-60s║${RST}\n" "${OLLAMA_MODEL}"
printf "${GRN}${BLD}  ╠═════════════════════════════════════════════════════════════════════════╣${RST}\n"
printf "${GRN}${BLD}  ║  API     →  http://localhost:8080/generate                              ║${RST}\n"
printf "${GRN}${BLD}  ║  Docs    →  http://localhost:8080/docs                                  ║${RST}\n"
printf "${GRN}${BLD}  ║  Health  →  http://localhost:8080/health                                ║${RST}\n"
printf "${GRN}${BLD}  ╠═════════════════════════════════════════════════════════════════════════╣${RST}\n"
printf "${GRN}${BLD}  ║  TUI     →  docker exec -it localscript-app python tui/app.py           ║${RST}\n"
printf "${GRN}${BLD}  ╚═════════════════════════════════════════════════════════════════════════╝${RST}\n"
printf '\n'

# ── Forward signals to uvicorn and wait ───────────────────────────────────────
trap 'kill -TERM "$UVICORN_PID" 2>/dev/null' INT TERM
wait "$UVICORN_PID"
