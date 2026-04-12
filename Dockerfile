# syntax=docker/dockerfile:1
FROM python:3.12-slim

# System deps + Lua symlinks — single layer.
# grep is already present in python:3.12-slim, no need to install it.
RUN apt-get update && apt-get install -y --no-install-recommends \
        lua5.4 \
        curl \
    && ln -sf /usr/bin/lua5.4 /usr/local/bin/lua \
    && ln -sf /usr/bin/luac5.4 /usr/local/bin/luac \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Install Python deps.
# BuildKit cache keeps downloaded packages between rebuilds — pip only fetches
# what changed, even when requirements.txt is updated.
COPY requirements.txt .
RUN --mount=type=cache,target=/root/.cache/pip \
    pip install -r requirements.txt

# Bake the sentence-transformers model into the image at build time.
# Explicit path (/app/models) instead of the hidden ~/.cache default —
# the layer is re-run only when the pip layer above changes.
ENV SENTENCE_TRANSFORMERS_HOME=/app/models
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2')"

# Application code last — it changes most often and should not bust the
# expensive pip + model layers above.
COPY app/ ./app/
COPY tui/ ./tui/
COPY --chmod=755 entrypoint.sh /entrypoint.sh

# All runtime config in one ENV instruction (one layer).
# /data/chroma is created automatically by Docker when the volume is mounted.
ENV PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    CHROMA_PATH=/data/chroma \
    OLLAMA_BASE_URL=http://host.docker.internal:11434 \
    OLLAMA_MODEL=qwen3.5:9b

EXPOSE 8080
ENTRYPOINT ["/entrypoint.sh"]
