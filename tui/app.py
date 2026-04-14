"""
LocalScript TUI — Claude Code-style terminal interface.

Commands:
  /new     — start a new conversation session
  /resume  — resume a previous session (shows picker)
  /help    — show available commands

Usage:
  python tui/app.py [--server http://localhost:8080]
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import uuid
from datetime import datetime
from pathlib import Path

import subprocess

import httpx
import websockets
from textual import events, on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Vertical
from textual.widget import Widget
from textual.widgets import Input, Label, Static, TextArea

sys.path.insert(0, str(Path(__file__).parent.parent))

DEFAULT_SERVER = "http://localhost:8080"
SESSIONS_FILE = Path.home() / ".config" / "localscript" / "sessions.json"
MAX_SESSIONS = 30

AGENTS = [
    ("context_analyzer",  "Context",   "⬡", False),
    ("schema_inferencer", "Schema",    "⬡", True),
    ("intent_extractor",  "Intent",    "⬡", False),
    ("pattern_matcher",   "Pattern",   "⬡", False),
    ("rag_retriever",     "RAG",       "⬡", False),
    ("template_match",    "Template",  "⬡", False),
    ("clarification",     "Clarify",   "⬡", True),
    ("planner",           "Planner",   "⬡", False),
    ("code_generator",    "Generator", "⬡", False),
    ("critic",            "Critic",    "⬡", True),
    ("syntax_validator",  "Syntax",    "⬡", False),
    ("runtime_tester",    "Runtime",   "⬡", True),
    ("refiner",           "Refiner",   "⬡", False),
    ("explainability",    "Explain",   "⬡", True),
    ("final_judge",       "Judge",     "⬡", True),
    ("formatter",         "Formatter", "⬡", False),
]

STATUS_ICON = {
    "idle":   "⬡",
    "active": "⟳",
    "done":   "⬢",
    "skip":   "·",
    "error":  "✗",
}


# ── Session persistence ────────────────────────────────────────────────────────

class SessionManager:
    def __init__(self) -> None:
        SESSIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
        self._data = self._load()

    def _load(self) -> dict:
        if SESSIONS_FILE.exists():
            try:
                return json.loads(SESSIONS_FILE.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {"sessions": []}

    def save(self, session_id: str, title: str, history: list) -> None:
        sessions: list[dict] = self._data["sessions"]
        existing = next((s for s in sessions if s["id"] == session_id), None)
        if existing:
            existing.update({"title": title, "history": history,
                             "updated_at": datetime.now().isoformat()})
            sessions.remove(existing)
            sessions.insert(0, existing)
        else:
            sessions.insert(0, {
                "id": session_id,
                "title": title,
                "created_at": datetime.now().isoformat(),
                "updated_at": datetime.now().isoformat(),
                "history": history,
            })
        self._data["sessions"] = sessions[:MAX_SESSIONS]
        SESSIONS_FILE.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def list_sessions(self, exclude_id: str = "") -> list[dict]:
        return [s for s in self._data["sessions"] if s["id"] != exclude_id]

    def get(self, session_id: str) -> dict | None:
        return next((s for s in self._data["sessions"] if s["id"] == session_id), None)


# ── Widgets ───────────────────────────────────────────────────────────────────

class SidePanel(Static):
    """Left sidebar — pipeline agents + session stats."""

    DEFAULT_CSS = """
    SidePanel {
        width: 24;
        height: 100%;
        background: #111111;
        border-right: tall #5a5a5a;
        padding: 1 1;
    }
    SidePanel.hidden {
        display: none;
    }
    SidePanel .brand     { color: #cc785c; text-style: bold; }
    SidePanel .sess-id   { color: #3a3a3a; height: 1; margin-bottom: 1; }
    SidePanel .sep       { color: #242424; margin: 1 0; }
    SidePanel .ag        { height: 1; color: #3a3a3a; }
    SidePanel .ag.active { color: #d4a050; text-style: bold; }
    SidePanel .ag.done   { color: #4a8f4a; }
    SidePanel .ag.skip   { color: #2a2a2a; }
    SidePanel .ag.error  { color: #8f3a3a; }
    SidePanel .stat      { height: 1; color: #3a3a3a; }
    SidePanel .stat-val  { color: #555555; }
    """

    def compose(self) -> ComposeResult:
        yield Label("LocalScript", classes="brand")
        yield Label("", id="s-session", classes="sess-id")
        yield Label("─" * 20, classes="sep")
        for agent_id, label, _, creative in AGENTS:
            star = "✦" if creative else " "
            yield Label(f"⬡ {star} {label}", id=f"ag-{agent_id}", classes="ag")
        yield Label("─" * 20, classes="sep")
        yield Label("llm  —", id="s-llm",  classes="stat")
        yield Label("src  —", id="s-src",  classes="stat")
        yield Label("conf —", id="s-conf", classes="stat")
        yield Label("kb   —", id="s-kb",   classes="stat")

    def set_session(self, session_id: str, turns: int = 0) -> None:
        short = session_id[:8]
        turns_str = f"  {turns}t" if turns else ""
        try:
            self.query_one("#s-session", Label).update(f"{short}{turns_str}")
        except Exception:
            pass

    def set_agent(self, agent_id: str, status: str, badge: str = "") -> None:
        try:
            lbl = self.query_one(f"#ag-{agent_id}", Label)
        except Exception:
            return
        icon = STATUS_ICON.get(status, "⬡")
        label = next((a[1] for a in AGENTS if a[0] == agent_id), agent_id)
        creative = next((a[3] for a in AGENTS if a[0] == agent_id), False)
        star = "✦" if creative else " "
        suffix = f" [{badge}]" if badge else ""
        lbl.update(f"{icon} {star} {label}{suffix}")
        lbl.set_classes(f"ag {status}")

    def reset(self) -> None:
        for agent_id, label, _, creative in AGENTS:
            star = "✦" if creative else " "
            try:
                lbl = self.query_one(f"#ag-{agent_id}", Label)
                lbl.update(f"⬡ {star} {label}")
                lbl.set_classes("ag")
            except Exception:
                pass
        self._clear_stats()

    def _clear_stats(self) -> None:
        for sid in ("s-llm", "s-src", "s-conf", "s-kb"):
            try:
                key = sid.split("-")[1]
                self.query_one(f"#{sid}", Label).update(f"{key}  —")
            except Exception:
                pass

    def update_stats(self, meta: dict) -> None:
        def _set(wid: str, text: str) -> None:
            try:
                self.query_one(f"#{wid}", Label).update(text)
            except Exception:
                pass

        llm = meta.get("llm_calls")
        if llm is not None:
            _set("s-llm", f"llm  {llm}")

        src = meta.get("source")
        if src:
            _set("s-src", f"src  {src[:10]}")

        conf = meta.get("confidence")
        if conf is not None:
            _set("s-conf", f"conf {int(conf * 100)}%")

        kb = meta.get("kb")
        if kb:
            _set("s-kb", f"kb   {kb.get('total', '—')}")


class SelectableLog(TextArea):
    """Append-only selectable log widget.

    Wraps TextArea in read_only mode so users can select and copy any text
    (Ctrl+C, Shift+arrows, click+drag) while programmatic appends still work
    via the internal edit() / insert() path which bypasses the read_only gate.

    Ctrl+C copies the selected text to the host clipboard via OSC 52
    (works through Docker PTY / SSH without needing X11 or clipboard tools).
    When nothing is selected, Ctrl+C falls through to the app's quit action.
    """

    DEFAULT_CSS = """
    SelectableLog {
        height: 1fr;
        background: #0a0a0a;
        border: none;
        padding: 0 2;
        color: #cccccc;
        scrollbar-background: #0a0a0a;
        scrollbar-color: #2a2a2a;
        scrollbar-color-hover: #3a3a3a;
    }
    """

    BINDINGS = [
        Binding("ctrl+c", "copy_to_clipboard", "Copy", show=False),
    ]

    def action_copy_to_clipboard(self) -> None:
        """Copy selected text via OSC 52; fall through to quit when nothing is selected."""
        text = self.selected_text
        if not text:
            self.app.action_quit()
            return
        encoded = base64.b64encode(text.encode()).decode()
        sys.stdout.write(f"\033]52;c;{encoded}\a")
        sys.stdout.flush()
        _write_clipboard(text)
        self.app.notify(f"Скопировано {len(text)} симв.", timeout=2)

    def append_text(self, text: str) -> None:
        """Append *text* to the log and scroll to the bottom."""
        end = self.document.end
        self.insert(text, location=end)
        self.scroll_end(animate=False)


class ChatLog(Widget):
    """Main conversation area — plain-text, fully selectable."""

    DEFAULT_CSS = """
    ChatLog {
        height: 1fr;
        background: #0a0a0a;
    }
    """

    def compose(self) -> ComposeResult:
        yield SelectableLog(
            id="selectable-log",
            read_only=True,
            show_line_numbers=False,
            soft_wrap=True,
        )

    def _log(self) -> SelectableLog:
        return self.query_one("#selectable-log", SelectableLog)

    def get_plain_text(self) -> str:
        return self._log().text

    def push_user(self, text: str) -> None:
        ts = datetime.now().strftime("%H:%M")
        self._log().append_text(f"\n❯ {text}  {ts}\n")

    def push_code(self, code: str, source: str = "") -> None:
        tag = f" · {source}" if source else ""
        self._log().append_text(f"\n❮lua❯{tag}\n{code.strip()}\n")

    def push_explanation(self, text: str) -> None:
        if text:
            self._log().append_text(f"  💡 {text}\n")

    def push_runtime_output(self, output: str | None, note: str | None = None) -> None:
        """Вывод последнего прогона Lua (runtime_tester) под объяснением."""
        if note == "no_context":
            self._log().append_text(
                "  ⚙ Прогон Lua не выполнялся (нет JSON контекста wf для заглушки)\n"
            )
            return
        if not output:
            return
        text = output.strip()
        if not text:
            return
        if "\n" in text:
            self._log().append_text("  ⚙ Результат прогона:\n")
            for line in text.splitlines():
                self._log().append_text(f"     {line}\n")
        else:
            self._log().append_text(f"  ⚙ Результат прогона: {text}\n")

    def push_clarification(self, text: str) -> None:
        self._log().append_text(f"\n◆ {text}\n")

    def push_system(self, text: str, icon: str = "·") -> None:
        self._log().append_text(f"\n{icon} {text}\n")

    def push_process(self, text: str, icon: str = "·") -> None:
        """Inline annotation for intermediate agent reasoning."""
        self._log().append_text(f"  {icon} {text}\n")

    def push_error(self, text: str) -> None:
        self._log().append_text(f"\n✗ {text}\n")

    def push_separator(self) -> None:
        self._log().append_text(f"\n{'─' * 60}\n")

    def push_session_list(self, sessions: list[dict]) -> None:
        self._log().append_text("\nСохранённые сессии:\n\n")
        if not sessions:
            self._log().append_text("  Нет сохранённых сессий.\n")
            return
        for i, s in enumerate(sessions[:15], 1):
            ts = (s.get("updated_at") or s.get("created_at", ""))[:16].replace("T", " ")
            title = s.get("title", "untitled")[:46]
            turns = len([m for m in s.get("history", []) if m.get("role") == "user"])
            self._log().append_text(f"  {i:>2}  {ts}  {title}  {turns}t\n")
        self._log().append_text("\nВведите номер и нажмите Enter  ·  /new для отмены\n")

    def push_history_replay(self, history: list) -> None:
        """Show last few turns of a resumed session."""
        recent = [m for m in history if m.get("role") in ("user", "assistant")][-6:]
        if not recent:
            return
        self._log().append_text("\n── resumed ──\n\n")
        for msg in recent:
            if msg["role"] == "user":
                self.push_user(msg["content"])
            else:
                content = msg["content"]
                if content.startswith("lua{") and content.endswith("}lua"):
                    self.push_code(content[4:-4].strip(), "history")
                else:
                    self.push_clarification(content)
        self._log().append_text("\n── continue ──\n\n")

    def clear(self) -> None:
        self._log().load_text("")


def _try_split_prompt_and_wf_context(text: str) -> tuple[str, dict] | None:
    """Если буфер вида «текст задачи» + JSON объекта (с первой «{»), вернуть (prompt, context).

    Совпадает с блоками из demo/video-plan: строка запроса, затем многострочный ``{"wf": ...}``.
    """
    raw = text.strip()
    if "{" not in raw:
        return None
    brace = raw.find("{")
    prompt = raw[:brace].strip()
    json_part = raw[brace:]
    try:
        ctx = json.loads(json_part)
    except json.JSONDecodeError:
        return None
    if not isinstance(ctx, dict):
        return None
    return (prompt, ctx)


class PromptInput(Input):
    """Одиночная строка ввода; вставка многострочного текста — иначе Textual берёт только 1-ю строку."""

    async def _on_paste(self, event: events.Paste) -> None:
        text = event.text or ""
        if not text:
            event.stop()
            return
        split = _try_split_prompt_and_wf_context(text)
        if split is not None:
            prompt, ctx = split
            bar = self.parent
            if bar is not None and hasattr(bar, "apply_prompt_and_context"):
                bar.apply_prompt_and_context(prompt, ctx)
            event.stop()
            return
        line = text.splitlines()[0]
        self.insert_text_at_cursor(line)
        event.stop()


class InputBar(Static):
    """Bottom input — supports paste, slash commands, JSON context."""

    DEFAULT_CSS = """
    InputBar {
        height: auto;
        background: #0f0f0f;
        border-top: tall #5a5a5a;
        padding: 0 1;
    }
    InputBar .ctx-wrap {
        height: auto;
        display: none;
        margin-bottom: 1;
    }
    InputBar .ctx-wrap.visible { display: block; }
    InputBar TextArea {
        height: 6;
        background: #0d0d0d;
        border: tall #4a4a4a;
        color: #888888;
    }
    InputBar Input {
        background: #0f0f0f;
        border: none;
        color: #e8e8e8;
        padding: 0 1;
        height: 3;
    }
    InputBar Input:focus { border: none; background: #0f0f0f; }
    InputBar .hint { color: #2a2a2a; height: 1; padding: 0 1; }
    """

    def compose(self) -> ComposeResult:
        with Vertical(classes="ctx-wrap", id="ctx-wrap"):
            yield TextArea(
                '{"wf": {"vars": {}}}',
                id="ctx-input",
                language="json",
            )
        yield PromptInput(
            placeholder="Опишите задачу…  /new  /resume  /save  /clear  /help",
            id="prompt-input",
        )
        yield Label(
            "  [dim #2a2a2a]Enter[/dim #2a2a2a] отправить  "
            "[dim #2a2a2a]Ctrl+V[/dim #2a2a2a] вставить  "
            "[dim #2a2a2a]Ctrl+E[/dim #2a2a2a] JSON  "
            "[dim #2a2a2a]Ctrl+L[/dim #2a2a2a] очистить  "
            "[dim #2a2a2a]Ctrl+B[/dim #2a2a2a] панель  "
            "[dim #2a2a2a]Tab[/dim #2a2a2a] фокус на ответ  "
            "[dim #2a2a2a]/copy[/dim #2a2a2a] копировать код  "
            "[dim #2a2a2a]Ctrl+C×2[/dim #2a2a2a] выход",
            classes="hint",
        )

    def toggle_context(self) -> None:
        wrap = self.query_one("#ctx-wrap")
        if "visible" in wrap.classes:
            wrap.remove_class("visible")
        else:
            wrap.add_class("visible")
            self.query_one("#ctx-input", TextArea).focus()

    def get_prompt(self) -> str:
        return self.query_one("#prompt-input", Input).value.strip()

    def get_context(self) -> dict | None | str:
        wrap = self.query_one("#ctx-wrap")
        if "visible" not in wrap.classes:
            return None
        raw = self.query_one("#ctx-input", TextArea).text.strip()
        if not raw or raw == '{"wf": {"vars": {}}}':
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return "__invalid__"

    def clear_prompt(self) -> None:
        self.query_one("#prompt-input", Input).value = ""

    def focus_prompt(self) -> None:
        self.query_one("#prompt-input", Input).focus()

    def apply_prompt_and_context(self, prompt: str, context: dict) -> None:
        """Заполнить строку задачи и панель JSON (показать контекст)."""
        pin = self.query_one("#prompt-input", Input)
        pin.value = prompt
        pin.cursor_position = len(prompt)
        wrap = self.query_one("#ctx-wrap")
        wrap.add_class("visible")
        ta = self.query_one("#ctx-input", TextArea)
        ta.text = json.dumps(context, ensure_ascii=False, indent=2)
        pin.focus()

    def reset_context(self) -> None:
        """Вернуть JSON контекста к шаблону и скрыть панель (для /new)."""
        ta = self.query_one("#ctx-input", TextArea)
        ta.text = '{"wf": {"vars": {}}}'
        wrap = self.query_one("#ctx-wrap")
        wrap.remove_class("visible")


# ── Clipboard helper ─────────────────────────────────────────────────────────

def _read_clipboard() -> str:
    """Read text from system clipboard.

    Tries, in order:
      1. xclip   (Linux X11)
      2. xsel    (Linux X11 alternative)
      3. wl-paste (Wayland)
      4. pbpaste  (macOS)
    Returns empty string on failure.
    """
    for cmd in (
        ["xclip",    "-selection", "clipboard", "-o"],
        ["xsel",     "--clipboard", "--output"],
        ["wl-paste", "--no-newline"],
        ["pbpaste"],
    ):
        try:
            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=2
            )
            if result.returncode == 0:
                return result.stdout
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue
    return ""


def _write_clipboard(text: str) -> bool:
    """Write text to system clipboard.

    Tries, in order:
      1. xclip   (Linux X11)
      2. xsel    (Linux X11 alternative)
      3. wl-copy (Wayland)
      4. pbcopy  (macOS)
    Returns True on success, False if all tools failed.
    """
    for cmd in (
        ["xclip",  "-selection", "clipboard"],
        ["xsel",   "--clipboard", "--input"],
        ["wl-copy"],
        ["pbcopy"],
    ):
        try:
            result = subprocess.run(
                cmd, input=text, capture_output=True, text=True, timeout=2
            )
            if result.returncode == 0:
                return True
        except (FileNotFoundError, subprocess.TimeoutExpired):
            continue
    return False


# ── Thinking animation ────────────────────────────────────────────────────────

# Star morphs through Unicode 8-pointed star variants (✶..✻..✾..back),
# dots pulse in sync — both animate every frame for a flowing effect.
_THINKING_FRAMES = [
    "✶ thinking   ",
    "✷ thinking·  ",
    "✸ thinking·· ",
    "✹ thinking···",
    "✺ thinking·· ",
    "✻ thinking·  ",
    "✼ thinking   ",
    "✽ thinking·  ",
    "✾ thinking·· ",
    "✿ thinking···",
    "✾ thinking·· ",
    "✽ thinking·  ",
    "✼ thinking   ",
    "✻ thinking·  ",
    "✺ thinking·· ",
    "✹ thinking···",
    "✸ thinking·· ",
    "✷ thinking·  ",
]


class ThinkingBar(Static):
    """Animated thinking strip shown below the chat output while pipeline runs."""

    DEFAULT_CSS = """
    ThinkingBar {
        height: 1;
        background: #0d0d14;
        color: #7c3aed;
        padding: 0 2;
        display: none;
    }
    ThinkingBar.active {
        display: block;
    }
    """

    _frame: int = 0
    _timer = None

    def start(self) -> None:
        self._frame = 0
        self.update(_THINKING_FRAMES[0])
        self.add_class("active")
        self._timer = self.set_interval(0.35, self._tick)

    def stop(self) -> None:
        if self._timer is not None:
            self._timer.stop()
            self._timer = None
        self.remove_class("active")

    def _tick(self) -> None:
        self._frame = (self._frame + 1) % len(_THINKING_FRAMES)
        self.update(_THINKING_FRAMES[self._frame])


# ── Main Application ──────────────────────────────────────────────────────────

class LocalScriptTUI(App):
    """LocalScript — Claude Code-style Lua generation terminal."""


    CSS = """
    Screen {
        layout: horizontal;
        background: #0a0a0a;
    }
    #main-col {
        layout: vertical;
        width: 1fr;
        height: 100%;
    }
    #top-bar {
        dock: top;
        height: 1;
        background: #111111;
        color: #2a2a2a;
        padding: 0 2;
        border-bottom: tall #5a5a5a;
    }
    """

    BINDINGS = [
        Binding("ctrl+e", "toggle_context",  show=False),
        Binding("ctrl+l", "clear_chat",      show=False),
        Binding("ctrl+v", "paste",           show=False),
        Binding("ctrl+y", "copy_selection",  show=False),
        Binding("ctrl+b", "toggle_sidebar",  show=False),
        Binding("ctrl+c", "quit",            show=False),
    ]

    server_url: str = DEFAULT_SERVER

    def __init__(self, **kwargs) -> None:
        super().__init__(**kwargs)
        self._sessions = SessionManager()
        self._session_id: str = ""
        self._history: list[dict] = []
        self._generating: bool = False
        self._waiting_for_resume: bool = False
        self._resume_cache: list[dict] = []
        self._last_prompt: str = ""         # last user prompt (for /save)
        self._last_raw_code: str = ""       # last lua{...}lua wrapped code (for /save)
        self._quit_pending: bool = False    # waiting for second Ctrl+C
        self._quit_timer = None             # timer handle to reset _quit_pending
        self._new_session(silent=True)

    def _new_session(self, silent: bool = False) -> None:
        self._session_id = str(uuid.uuid4())
        self._history = []
        self._waiting_for_resume = False
        self._resume_cache = []
        if not silent:
            side = self.query_one("#side-panel", SidePanel)
            side.set_session(self._session_id)
            side.reset()
            try:
                self.query_one("#input-bar", InputBar).reset_context()
            except Exception:
                pass

    def _session_title(self) -> str:
        return next(
            (m["content"][:60] for m in self._history if m["role"] == "user"),
            "untitled",
        )

    def _autosave(self) -> None:
        if self._history:
            self._sessions.save(
                self._session_id, self._session_title(), self._history
            )

    # ── Lifecycle ─────────────────────────────────────────────────────────────

    def compose(self) -> ComposeResult:
        yield Label(
            " LocalScript  ·  100% local  ·  qwen3.5:9b  ·  /help для справки",
            id="top-bar",
        )
        yield SidePanel(id="side-panel")
        with Vertical(id="main-col"):
            yield ChatLog(id="chat-log")
            yield ThinkingBar(id="thinking-bar")
            yield InputBar(id="input-bar")

    def on_mount(self) -> None:
        side = self.query_one("#side-panel", SidePanel)
        side.set_session(self._session_id)
        chat = self.query_one("#chat-log", ChatLog)
        chat.push_system(
            "Добро пожаловать в LocalScript.  "
            "Введите задачу на Lua или /help", "◆"
        )
        self.query_one("#input-bar", InputBar).focus_prompt()

    # ── Actions ───────────────────────────────────────────────────────────────

    def action_toggle_context(self) -> None:
        self.query_one("#input-bar", InputBar).toggle_context()

    def action_clear_chat(self) -> None:
        self.query_one("#chat-log", ChatLog).clear()
        self.query_one("#side-panel", SidePanel).reset()

    def action_paste(self) -> None:
        """Paste from clipboard into the prompt input.

        Textual's Input widget already handles Ctrl+V natively in most
        terminals. This action is a fallback that reads the clipboard via
        xclip/xsel/pbpaste for terminals that intercept the keypress before
        Textual sees it.
        """
        text = _read_clipboard()
        if not text:
            return
        bar = self.query_one("#input-bar", InputBar)
        split = _try_split_prompt_and_wf_context(text)
        if split is not None:
            prompt, ctx = split
            bar.apply_prompt_and_context(prompt, ctx)
            return
        inp = self.query_one("#prompt-input", Input)
        # Insert at cursor position (append if cursor info not available)
        current = inp.value
        cursor = getattr(inp, "cursor_position", len(current))
        inp.value = current[:cursor] + text + current[cursor:]
        inp.cursor_position = cursor + len(text)
        inp.focus()

    def action_copy_selection(self) -> None:
        """Copy selected text from chat log via OSC 52 (works inside Docker/SSH)."""
        log = self.query_one("#selectable-log", SelectableLog)
        text = log.selected_text
        if not text:
            self.notify("Nothing selected", severity="warning", timeout=2)
            return
        encoded = base64.b64encode(text.encode()).decode()
        # OSC 52 writes directly to the host terminal's clipboard buffer —
        # works through Docker PTY and SSH without needing X11 or a clipboard daemon.
        sys.stdout.write(f"\033]52;c;{encoded}\a")
        sys.stdout.flush()
        self.notify(f"Copied {len(text)} chars", timeout=2)

    def action_toggle_sidebar(self) -> None:
        """Hide/show the left sidebar so terminal mouse-selection covers only the code area."""
        side = self.query_one("#side-panel", SidePanel)
        if "hidden" in side.classes:
            side.remove_class("hidden")
            self.notify("Панель показана", timeout=1)
        else:
            side.add_class("hidden")
            self.notify("Панель скрыта  ·  Ctrl+B вернуть", timeout=2)

    def action_quit(self) -> None:
        """Exit app. Requires two consecutive Ctrl+C presses to avoid accidents."""
        if self._quit_pending:
            self._autosave()
            self.exit()
        else:
            self._quit_pending = True
            try:
                self.query_one("#chat-log", ChatLog).push_system(
                    "Нажмите Ctrl+C ещё раз для выхода", "·"
                )
            except Exception:
                pass
            if self._quit_timer is not None:
                self._quit_timer.stop()
            self._quit_timer = self.set_timer(2.0, self._reset_quit_pending)

    def _reset_quit_pending(self) -> None:
        self._quit_pending = False
        self._quit_timer = None

    # ── Input handling ────────────────────────────────────────────────────────

    @on(Input.Submitted, "#prompt-input")
    def on_submit(self, event: Input.Submitted) -> None:
        if self._generating:
            return
        bar = self.query_one("#input-bar", InputBar)
        text = bar.get_prompt()
        if not text:
            return
        bar.clear_prompt()

        if text.startswith("/"):
            self._handle_command(text)
            return

        if self._waiting_for_resume:
            self._do_resume_select(text)
            return

        ctx = bar.get_context()
        if ctx == "__invalid__":
            self.query_one("#chat-log", ChatLog).push_error(
                "Невалидный JSON в контексте"
            )
            return
        self._generate(prompt=text, context=ctx)

    # ── Slash commands ────────────────────────────────────────────────────────

    def _handle_command(self, text: str) -> None:
        cmd = text.strip().lower().split()[0]
        chat = self.query_one("#chat-log", ChatLog)
        side = self.query_one("#side-panel", SidePanel)

        if cmd == "/new":
            self._autosave()
            self._new_session()
            side.set_session(self._session_id)
            chat.push_separator()
            chat.push_system(f"Новая сессия  ·  {self._session_id[:8]}", "◆")

        elif cmd == "/resume":
            sessions = self._sessions.list_sessions(exclude_id=self._session_id)
            if not sessions:
                chat.push_system("Нет сохранённых сессий. Начните диалог и он сохранится автоматически.")
                return
            self._resume_cache = sessions
            self._waiting_for_resume = True
            chat.push_session_list(sessions)

        elif cmd == "/save":
            self._do_save()

        elif cmd == "/copy":
            self._do_copy_last_code(chat)

        elif cmd == "/clear":
            chat.clear()
            side.reset()

        elif cmd == "/help":
            chat.push_system(
                "/new     — начать новую сессию\n"
                "  /resume  — список сохранённых сессий\n"
                "  /save    — сохранить последний результат в базу знаний\n"
                "  /copy    — скопировать последний код (без выделения мышью)\n"
                "  /clear   — очистить экран и сбросить статусы агентов\n"
                "  /help    — эта справка\n"
                "\n"
                "  Enter    — отправить запрос\n"
                "  Ctrl+shift+V   — вставить из буфера обмена\n"
                "  Ctrl+L   — очистить экран\n"
                "  Ctrl+B   — скрыть/показать боковую панель (для удобного выделения)\n"
                "  Ctrl+shift+C   — копировать выделенный текст (в области ответа)\n"
                "  Ctrl+C×2 — выход (при пустом выделении / в поле ввода)\n"
                "◆",
            )

        else:
            chat.push_error(f"Неизвестная команда: {cmd}  (введите /help)")

    def _do_copy_last_code(self, chat: "ChatLog") -> None:
        """Copy last generated Lua code to clipboard via OSC 52 (no mouse selection needed)."""
        if not self._last_raw_code:
            chat.push_system("Нечего копировать — сначала сгенерируйте код", "·")
            return
        clean = (
            self._last_raw_code[4:-4].strip()
            if self._last_raw_code.startswith("lua{") and self._last_raw_code.endswith("}lua")
            else self._last_raw_code.strip()
        )
        encoded = base64.b64encode(clean.encode()).decode()
        sys.stdout.write(f"\033]52;c;{encoded}\a")
        sys.stdout.flush()
        _write_clipboard(clean)
        chat.push_system(f"Код скопирован в буфер  ·  {len(clean)} симв.", "◆")

    def _do_save(self) -> None:
        """Save last generated result to knowledge base via /kb/save."""
        chat = self.query_one("#chat-log", ChatLog)
        if not self._last_prompt or not self._last_raw_code:
            chat.push_system("Нечего сохранять — сначала сгенерируйте код", "·")
            return
        self._save_to_kb()

    @work(exclusive=False)
    async def _save_to_kb(self) -> None:
        """Async HTTP call to POST /kb/save."""
        chat = self.query_one("#chat-log", ChatLog)
        url = self.server_url + "/kb/save"
        try:
            async with httpx.AsyncClient(timeout=10) as client:
                resp = await client.post(url, json={
                    "prompt": self._last_prompt,
                    "code": self._last_raw_code,
                    "description": "user-saved",
                })
                resp.raise_for_status()
                data = resp.json()
                kb = data.get("kb", {})
                chat.push_system(
                    f"Сохранено в базу знаний  ·  "
                    f"всего: {kb.get('total', '?')}  "
                    f"(seed: {kb.get('seeded', '?')}  learned: {kb.get('learned', '?')})",
                    "◆",
                )
        except Exception as exc:
            chat.push_error(f"Ошибка сохранения: {exc}")

    def _do_resume_select(self, text: str) -> None:
        chat = self.query_one("#chat-log", ChatLog)
        side = self.query_one("#side-panel", SidePanel)
        self._waiting_for_resume = False

        # Allow /new while in resume picker
        if text.strip().lower() == "/new":
            self._handle_command("/new")
            return

        try:
            idx = int(text.strip()) - 1
            if idx < 0:
                raise IndexError
            session = self._resume_cache[idx]
        except (ValueError, IndexError):
            chat.push_error(
                f"Неверный выбор: '{text}'.  "
                "Введите число из списка или /resume снова."
            )
            return

        # Save current session before switching
        self._autosave()

        # Restore selected session
        self._session_id = session["id"]
        self._history = list(session.get("history", []))
        turns = len([m for m in self._history if m["role"] == "user"])
        side.set_session(self._session_id, turns)
        side.reset()

        ts = (session.get("updated_at") or session.get("created_at", ""))[:16].replace("T", " ")
        chat.push_separator()
        chat.push_system(
            f"Сессия восстановлена  ·  {self._session_id[:8]}  ·  {ts}  ·  {turns} запросов",
            "◆",
        )
        chat.push_history_replay(self._history)

    # ── Agent event rendering ─────────────────────────────────────────────────

    def _render_agent_event(
        self, chat: "ChatLog", agent_id: str, status: str, msg: dict
    ) -> None:
        """Render interesting intermediate agent events into the chat log."""
        if status != "done":
            return

        # Critic — show issues or approval
        if agent_id == "critic":
            issues = msg.get("issues", [])
            note = msg.get("note", "")
            if issues:
                text = "  ".join(f"· {i}" for i in issues[:3])
                suffix = f"  …+{len(issues)-3}" if len(issues) > 3 else ""
                chat.push_process(f"Critic: {text}{suffix}", "⚠")
            elif note:
                chat.push_process(f"Critic: {note}", "✓")

        # Critic template gate — show rejection reason
        elif agent_id == "critic" and msg.get("note"):
            chat.push_process(f"Template gate: {msg['note']}", "⛔")

        # Code generator — mode changes (revision, judge_regen)
        elif agent_id == "code_generator":
            mode = msg.get("mode", "")
            if mode in ("revision", "judge_regen", "judge_regenerated", "regen", "regenerated"):
                chat.push_process(f"Generator: {mode}", "↻")

        # Refiner — show what it's fixing
        elif agent_id == "refiner":
            reason = msg.get("reason", "")
            if reason:
                chat.push_process(f"Refiner: fixing {reason}", "🔧")

        # Final judge — show verdict
        elif agent_id == "final_judge":
            accepted = msg.get("accepted", True)
            comment = msg.get("comment", "")
            if not accepted and comment:
                chat.push_process(f"Judge rejected: {comment}", "✗")
            elif accepted and msg.get("attempt", 1) > 1:
                chat.push_process("Judge accepted on retry", "✓")

        # Template critic gate rejection
        elif agent_id == "template_match" and status == "done":
            pass  # handled above via critic event

        # Schema inferencer — show inferred vars
        elif agent_id == "schema_inferencer":
            vars_list = msg.get("vars", [])
            if vars_list:
                chat.push_process(
                    f"Schema: {', '.join(str(v).split('.')[-1] for v in vars_list[:4])}", "◈"
                )

        # Syntax validator error
        elif agent_id == "syntax_validator":
            error = msg.get("error")
            if error and error != "None":
                chat.push_process(f"Syntax: {error}", "⚠")

    # ── Generation ────────────────────────────────────────────────────────────

    @work(exclusive=True)
    async def _generate(self, prompt: str, context: dict | None) -> None:
        self._generating = True
        chat = self.query_one("#chat-log", ChatLog)
        side = self.query_one("#side-panel", SidePanel)
        thinking = self.query_one("#thinking-bar", ThinkingBar)

        chat.push_user(prompt)
        side.reset()
        thinking.start()

        ws_url = (
            self.server_url
            .replace("http://", "ws://")
            .replace("https://", "wss://")
        ) + "/ws/pipeline"

        try:
            async with websockets.connect(ws_url, ping_timeout=None) as ws:
                payload: dict = {
                    "prompt": prompt,
                    "session_id": self._session_id,
                    "history": self._history,
                    "chat_mode": True,
                }
                if context:
                    payload["context"] = context
                await ws.send(json.dumps(payload))

                async for raw_msg in ws:
                    msg = json.loads(raw_msg)
                    mtype = msg.get("type")

                    # ── Final result ──────────────────────────────────────────
                    if mtype == "result":
                        code: str = msg.get("code", "")
                        explanation: str = msg.get("explanation", "")
                        source: str = msg.get("source", "")
                        clarification: str = msg.get("clarification", "")

                        if clarification:
                            # Conversational answer or clarification question from pipeline
                            chat.push_clarification(clarification)
                            self._history.append({"role": "user", "content": prompt})
                            self._history.append({"role": "assistant", "content": clarification})
                            self._autosave()

                        elif code:
                            clean = (
                                code[4:-4].strip()
                                if code.startswith("lua{") and code.endswith("}lua")
                                else code.strip()
                            )
                            self._last_prompt = prompt
                            self._last_raw_code = code
                            chat.push_code(clean, source)
                            if explanation:
                                chat.push_explanation(explanation)
                            meta_result = msg.get("meta") or {}
                            chat.push_runtime_output(
                                meta_result.get("runtime_output"),
                                meta_result.get("runtime_note"),
                            )

                            self._history.append({"role": "user", "content": prompt})
                            self._history.append({"role": "assistant", "content": code})
                            self._autosave()

                        meta = {
                            "llm_calls":  msg.get("meta", {}).get("llm_calls"),
                            "source":     source,
                            "confidence": msg.get("confidence"),
                            "kb":         msg.get("meta", {}).get("kb"),
                        }
                        side.update_stats(meta)
                        turns = len([m for m in self._history if m["role"] == "user"])
                        side.set_session(self._session_id, turns)
                        chat.push_separator()
                        break

                    if mtype == "error":
                        chat.push_error(msg.get("error", "Неизвестная ошибка"))
                        break

                    if mtype == "token":
                        continue  # tokens shown via final code block

                    # ── Pipeline agent event ──────────────────────────────────
                    agent_id = msg.get("agent", "")
                    ev_status = msg.get("status", "idle")
                    badge = ""
                    if "similarity" in msg:
                        badge = f"{msg['similarity'] * 100:.0f}%"
                    elif "pattern" in msg:
                        badge = msg["pattern"][:8]
                    elif "mode" in msg:
                        badge = msg["mode"]
                    elif "plan" in msg:
                        badge = f"{len(msg['plan'])}fn"
                    elif "round" in msg:
                        badge = f"r{msg['round']}"
                    side.set_agent(agent_id, ev_status, badge)

                    # ── Show intermediate reasoning in chat ───────────────────
                    self._render_agent_event(chat, agent_id, ev_status, msg)

        except ConnectionRefusedError:
            chat.push_error(f"Сервер недоступен: {self.server_url}")
        except Exception as exc:
            chat.push_error(str(exc))
        finally:
            self._generating = False
            self.query_one("#thinking-bar", ThinkingBar).stop()
            self.query_one("#input-bar", InputBar).focus_prompt()


# ── Entry point ───────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(description="LocalScript TUI")
    parser.add_argument(
        "--server",
        default=DEFAULT_SERVER,
        help="LocalScript API URL (default: http://localhost:8080)",
    )
    args = parser.parse_args()

    app = LocalScriptTUI()
    app.server_url = args.server
    # Inside Docker the PTY layer blocks terminal text selection/copy when
    # Textual's mouse reporting is active. Disable it so the host terminal
    # handles mouse events natively (right-click menu, selection, copy).
    in_docker = os.path.exists("/.dockerenv")
    app.run(mouse=not in_docker)


if __name__ == "__main__":
    main()
