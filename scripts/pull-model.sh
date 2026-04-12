#!/bin/sh
# pull-model.sh — download model via Ollama API with line-based progress bar.
# Runs inside the model-puller container (ollama/ollama image, Ubuntu-based).

YLW='\033[1;33m'
GRN='\033[0;32m'
CYN='\033[0;36m'
RED='\033[0;31m'
RST='\033[0m'

MODEL="${OLLAMA_MODEL:-qwen3.5:9b}"
API="${OLLAMA_HOST:-http://ollama:11434}"
STEP_FILE=/tmp/ls_pull_step
ERR_FILE=/tmp/ls_pull_err

# ── Check if model already cached ────────────────────────────────────────────
printf "${CYN}[model-puller] Checking ${MODEL} ...${RST}\n"

if ollama list 2>/dev/null | grep -q "${MODEL%%:*}"; then
    printf "${GRN}[model-puller] Model already cached — skipping download.${RST}\n"
    exit 0
fi

printf "${YLW}[model-puller] Pulling manifest ...${RST}\n"

# Reset counters
printf '0' > "${STEP_FILE}"
rm -f "${ERR_FILE}"

# ── Stream /api/pull — NDJSON, one JSON object per line ──────────────────────
# Notes:
#  - grep -o returns 1 when no match; || true prevents early exit
#  - exit inside a pipe subshell doesn't reach parent; use ERR_FILE to signal errors
#  - curl -s (no -f) so we can see error bodies from the API
curl -s -N -X POST "${API}/api/pull" \
    -H 'Content-Type: application/json' \
    -d "{\"name\":\"${MODEL}\",\"stream\":true}" | \
while IFS= read -r line; do

    # Detect API-level error (returned as JSON body with HTTP 200)
    err_msg=$(printf '%s' "$line" | grep -o '"error":"[^"]*"' | cut -d'"' -f4 || true)
    if [ -n "$err_msg" ]; then
        printf "${RED}[model-puller] API error: %s${RST}\n" "$err_msg" >&2
        printf '%s' "$err_msg" > "${ERR_FILE}"
        break
    fi

    completed=$(printf '%s' "$line" | grep -o '"completed":[0-9]*' | grep -o '[0-9]*$' || true)
    total=$(printf '%s' "$line"     | grep -o '"total":[0-9]*'     | grep -o '[0-9]*$' || true)
    status=$(printf '%s' "$line"    | grep -o '"status":"[^"]*"'   | cut -d'"' -f4      || true)

    if [ -n "$completed" ] && [ -n "$total" ] && [ "$total" -gt 0 ]; then
        pct=$((completed * 100 / total))
        last=$(cat "${STEP_FILE}" 2>/dev/null || printf '0')

        if [ "$pct" -gt "$last" ]; then
            printf '%d' "$pct" > "${STEP_FILE}"

            mb_done=$((completed / 1048576))
            mb_tot=$((total / 1048576))

            # ASCII progress bar (50 chars wide, 1 char per 2%)
            filled=$((pct / 2))
            bar=""
            i=0
            while [ $i -lt $filled ]; do bar="${bar}#"; i=$((i+1)); done
            while [ $i -lt 50 ];     do bar="${bar}-"; i=$((i+1)); done

            printf "${YLW}[model-puller] [%s] %3d%%  %d / %d MB${RST}\n" \
                   "$bar" "$pct" "$mb_done" "$mb_tot"
        fi

    elif [ -n "$status" ]; then
        case "$status" in
            "pulling manifest")        printf "${YLW}[model-puller] Pulling manifest ...${RST}\n" ;;
            "verifying sha256 digest") printf "${CYN}[model-puller] Verifying ...${RST}\n" ;;
            "writing manifest")        printf "${CYN}[model-puller] Writing manifest ...${RST}\n" ;;
            "success")                 printf "${GRN}[model-puller] Pull complete.${RST}\n" ;;
        esac
    fi
done

# Check if an API error was recorded from inside the pipeline
if [ -f "${ERR_FILE}" ]; then
    printf "${RED}[model-puller] Pull failed. See error above.${RST}\n" >&2
    exit 1
fi

# Verify model is now available
if ollama list 2>/dev/null | grep -q "${MODEL%%:*}"; then
    printf "${GRN}[model-puller] Done — model ready.${RST}\n"
    exit 0
else
    printf "${RED}[model-puller] ERROR: model not found after pull. Check Ollama logs.${RST}\n" >&2
    exit 1
fi
