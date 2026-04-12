"""
FastAPI application — LocalScript API server.
Endpoints: /generate, /chat, /health, /ws/pipeline
"""

import asyncio
import json
import os
import uuid
from contextlib import asynccontextmanager
from typing import Optional

import structlog
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from app.logging_config import configure_logging
configure_logging()
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from app.agents import ollama_client, rag_retriever, self_learner
from app.pipeline import PipelineEvent, run as pipeline_run

log = structlog.get_logger()

# Active WebSocket connections for pipeline events
_ws_connections: dict[str, WebSocket] = {}


def _env_flag(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Startup: warm up model (with retries) and seed ChromaDB."""
    log.info("startup", msg="Warming up Ollama model...")
    ok = False
    # entrypoint.sh already waits for Ollama; this loop is a safety net for
    # cases where the model takes extra time to load into GPU memory.
    for attempt in range(1, 25):  # up to ~2 minutes
        ok = await ollama_client.warmup()
        if ok:
            break
        log.info("startup", model_warmed=False, attempt=attempt,
                 msg="Model not ready, retrying in 5s...")
        await asyncio.sleep(5)
    log.info("startup", model_warmed=ok)

    if _env_flag("LOCALSCRIPT_RESET_LEARNED_ON_START", default=False):
        try:
            deleted = rag_retriever.delete_learned()
            log.info("startup", deleted_learned=deleted,
                     msg="Reset learned KB entries on startup")
        except Exception as e:
            log.warning("startup", kb_reset_error=str(e))

    log.info("startup", msg="Seeding ChromaDB with examples...")
    try:
        stats = rag_retriever.get_kb_stats()
        log.info("startup", kb_stats=stats)
    except Exception as e:
        log.warning("startup", kb_seed_error=str(e))

    yield

    # Cleanup
    client = ollama_client.get_client()
    if not client.is_closed:
        await client.aclose()


app = FastAPI(
    title="LocalScript",
    description="AI agent system for Lua code generation",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Request/Response models ──────────────────────────────────────────────────

class GenerateRequest(BaseModel):
    prompt: str
    context: Optional[dict] = None


class GenerateResponse(BaseModel):
    code: str
    explanation: Optional[str] = None
    confidence: Optional[float] = None
    source: Optional[str] = None
    meta: Optional[dict] = None


class ChatMessage(BaseModel):
    role: str  # "user" | "assistant"
    content: str


class ChatRequest(BaseModel):
    prompt: str
    context: Optional[dict] = None
    history: Optional[list[ChatMessage]] = None
    session_id: Optional[str] = None


# ── Endpoints ────────────────────────────────────────────────────────────────

@app.post("/generate", response_model=GenerateResponse)
async def generate(request: GenerateRequest):
    """
    Generate Lua code from natural language prompt.
    Main endpoint per OpenAPI contract.
    """
    log.info("generate", prompt=request.prompt[:80])

    result = await pipeline_run(
        prompt=request.prompt,
        context=request.context,
        chat_mode=False,
    )

    if "clarification" in result:
        return GenerateResponse(
            code="",
            explanation=result["clarification"],
            source="clarification",
        )

    return GenerateResponse(**_filter_response(result))


@app.post("/chat")
async def chat(request: ChatRequest):
    """
    Multi-turn chat endpoint with clarification support.
    Maintains conversation history for context.
    """
    session_id = request.session_id or str(uuid.uuid4())
    history = [m.model_dump() for m in (request.history or [])]

    log.info("chat", session_id=session_id, prompt=request.prompt[:80])

    result = await pipeline_run(
        prompt=request.prompt,
        context=request.context,
        history=history,
        chat_mode=True,
    )

    return {
        "session_id": session_id,
        **_filter_response(result),
    }


@app.get("/health")
async def health():
    """Health check with Ollama status and KB stats."""
    ollama_status = await ollama_client.health_check()

    try:
        kb_stats = rag_retriever.get_kb_stats()
    except Exception:
        kb_stats = {"error": "KB not available"}

    return {
        "status": "ok" if ollama_status["status"] == "ok" else "degraded",
        "ollama": ollama_status,
        "knowledge_base": kb_stats,
        "settings": {
            "auto_learn": self_learner.is_enabled(),
            "reset_learned_on_start": _env_flag("LOCALSCRIPT_RESET_LEARNED_ON_START", default=False),
        },
    }


@app.get("/kb/stats")
async def kb_stats():
    """Knowledge base statistics."""
    return rag_retriever.get_kb_stats()


class KbSaveRequest(BaseModel):
    prompt: str
    code: str
    description: Optional[str] = None


@app.post("/kb/save")
async def kb_save(request: KbSaveRequest):
    """Manually save a prompt+code pair to the knowledge base (triggered by /save)."""
    entry_id = rag_retriever.add_learned(
        prompt=request.prompt,
        code=request.code,
        description=request.description or "user-saved",
    )
    stats = rag_retriever.get_kb_stats()
    log.info("kb_save", entry_id=entry_id, prompt=request.prompt[:80])
    return {"saved": True, "entry_id": entry_id, "kb": stats}


@app.delete("/kb/learned")
async def kb_delete_learned():
    """Delete all user-saved (learned) entries from the knowledge base."""
    deleted = rag_retriever.delete_learned()
    stats = rag_retriever.get_kb_stats()
    log.info("kb_delete_learned", deleted=deleted)
    return {"deleted": deleted, "kb": stats}


@app.get("/", response_class=HTMLResponse)
async def root():
    return """<html><body>
    <h1>LocalScript API</h1>
    <p><a href="/docs">API Docs</a> | <a href="/health">Health</a></p>
    </body></html>"""


# ── WebSocket for real-time pipeline events ──────────────────────────────────

@app.websocket("/ws/pipeline")
async def websocket_pipeline(websocket: WebSocket):
    """
    WebSocket endpoint for real-time pipeline visualization.

    Client sends:
      {
        "prompt": "...",
        "context": {...},          # optional
        "history": [...],          # optional — conversation turns for /chat mode
        "chat_mode": true,         # optional — enable clarification questions
        "session_id": "..."        # optional — for logging
      }

    Server streams:
      {"agent": "...", "status": "active|done|skip", ...}  — pipeline events
      {"type": "token", "token": "..."}                    — code stream tokens
      {"type": "result", "code": "...", ...}               — final result
      {"type": "error", "error": "..."}                    — error
    """
    await websocket.accept()
    conn_id = str(uuid.uuid4())
    _ws_connections[conn_id] = websocket
    log.info("ws_connected", conn_id=conn_id)

    try:
        while True:
            data = await websocket.receive_text()
            request = json.loads(data)
            prompt = request.get("prompt", "")
            context = request.get("context")
            history = request.get("history") or []
            chat_mode = bool(request.get("chat_mode", False))
            session_id = request.get("session_id", conn_id)

            if not prompt:
                await websocket.send_json({"error": "prompt required"})
                continue

            log.info("ws_request", conn_id=conn_id, session_id=session_id,
                     chat_mode=chat_mode, history_len=len(history),
                     prompt=prompt[:80])

            # Event callback sends pipeline updates to WebSocket
            async def event_cb(event: PipelineEvent):
                try:
                    await websocket.send_json(event.to_dict())
                except Exception:
                    pass

            # Stream callback for code tokens
            async def stream_cb(token: str):
                try:
                    await websocket.send_json({"type": "token", "token": token})
                except Exception:
                    pass

            result = await pipeline_run(
                prompt=prompt,
                context=context,
                history=history,
                chat_mode=chat_mode,
                event_cb=event_cb,
                stream_cb=stream_cb,
            )

            await websocket.send_json({"type": "result", **_filter_response(result)})

    except WebSocketDisconnect:
        log.info("ws_disconnected", conn_id=conn_id)
    except Exception as e:
        log.error("ws_error", conn_id=conn_id, error=str(e))
        try:
            await websocket.send_json({"type": "error", "error": str(e)})
        except Exception:
            pass
    finally:
        _ws_connections.pop(conn_id, None)


def _filter_response(result: dict) -> dict:
    """Ensure response conforms to expected shape.

    Clarification / conversation answers are passed through as the
    ``clarification`` key so the TUI can render them as plain text
    rather than treating them as Lua code.
    """
    filtered: dict = {
        "code":        result.get("code") or "",
        "explanation": result.get("explanation") or "",
        "confidence":  result.get("confidence", 0.0),
        "source":      result.get("source") or "generated",
        "meta":        result.get("meta") or {},
    }
    # Propagate clarification / conversation text if present
    clarification = result.get("clarification")
    if clarification:
        filtered["clarification"] = clarification
        filtered["source"] = result.get("source") or "clarification"
    return filtered
