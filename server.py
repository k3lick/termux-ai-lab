#!/usr/bin/env python3
"""termux-ai-lab: small local chat server (127.0.0.1 by default).

No third-party dependencies. Works with a built-in demo model when no key is set.
"""
from __future__ import annotations

import json
import logging
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
import uuid
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib import error as urlerror
from urllib import request as urlrequest

ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"
DATA_DIR = ROOT / "data"
SESSIONS_FILE = DATA_DIR / "sessions.json"

REDACT_PATTERNS = [
    (re.compile(r"Bearer\s+[A-Za-z0-9._\-]+", re.I), "Bearer [REDACTED]"),
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}\b"), "[REDACTED_SK]"),
    (re.compile(r"\bghp_[A-Za-z0-9]{8,}\b"), "[REDACTED_GHP]"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{8,}\b"), "[REDACTED_GITHUB_PAT]"),
    (re.compile(r"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b"), "[REDACTED_TG_TOKEN]"),
]


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def redact(value) -> str:
    s = str(value)
    for pat, repl in REDACT_PATTERNS:
        s = pat.sub(repl, s)
    # Also redact env-looking key assignments in free text.
    s = re.sub(r"((?:API_KEY|TOKEN|SECRET|PASSWORD)\s*[=:]\s*)([^\s,;]+)", r"\1[REDACTED]", s, flags=re.I)
    return s


class RedactFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg = redact(record.msg)
            if record.args:
                if isinstance(record.args, tuple):
                    record.args = tuple(redact(a) for a in record.args)
                elif isinstance(record.args, dict):
                    record.args = {k: redact(v) for k, v in record.args.items()}
        except Exception:
            pass
        return True


def load_dotenv(path: Path) -> None:
    if not path.exists() or not path.is_file():
        return
    for raw in path.read_text(errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        if k.startswith("export "):
            k = k[7:].strip()
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", k):
            continue
        v = v.strip()
        if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
            v = v[1:-1]
        os.environ.setdefault(k, v)


def setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
        force=True,
    )
    for h in logging.getLogger().handlers:
        h.addFilter(RedactFilter())


log = logging.getLogger("termux-ai-lab")

STATE_LOCK = threading.Lock()
SESSIONS: dict[str, dict] = {}


def _default_state() -> dict:
    return {"version": 1, "sessions": []}


def load_sessions() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if not SESSIONS_FILE.exists():
        save_sessions()
        return
    try:
        raw = json.loads(SESSIONS_FILE.read_text(encoding="utf-8"))
    except Exception:
        raw = _default_state()
    sessions = raw.get("sessions", []) if isinstance(raw, dict) else []
    with STATE_LOCK:
        SESSIONS.clear()
        for s in sessions:
            if isinstance(s, dict) and s.get("id"):
                SESSIONS[s["id"]] = s


def save_sessions() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with STATE_LOCK:
        payload = {"version": 1, "sessions": list(SESSIONS.values())}
    tmp = SESSIONS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(SESSIONS_FILE)


def new_session(title: str | None = None) -> dict:
    sid = uuid.uuid4().hex[:12]
    session = {
        "id": sid,
        "title": (title or "New chat").strip()[:80] or "New chat",
        "created_at": utc_now(),
        "updated_at": utc_now(),
        "messages": [],
    }
    with STATE_LOCK:
        SESSIONS[sid] = session
    save_sessions()
    return session


def list_sessions() -> list[dict]:
    with STATE_LOCK:
        rows = []
        for s in SESSIONS.values():
            rows.append({
                "id": s["id"],
                "title": s.get("title", "New chat"),
                "created_at": s.get("created_at"),
                "updated_at": s.get("updated_at"),
                "message_count": len(s.get("messages", [])),
            })
    rows.sort(key=lambda r: r.get("updated_at") or "", reverse=True)
    return rows


def get_session(sid: str) -> dict | None:
    with STATE_LOCK:
        s = SESSIONS.get(sid)
        if not s:
            return None
        # shallow copy safe enough for JSON response
        return json.loads(json.dumps(s))


def append_message(sid: str, role: str, content: str) -> dict | None:
    with STATE_LOCK:
        s = SESSIONS.get(sid)
        if not s:
            return None
        msg = {"role": role, "content": content, "timestamp": utc_now()}
        s.setdefault("messages", []).append(msg)
        s["updated_at"] = msg["timestamp"]
        if role == "user" and s.get("title") in (None, "", "New chat"):
            s["title"] = content.strip().splitlines()[0][:60] or "New chat"
    save_sessions()
    return msg


def storage_free_bytes() -> int | None:
    try:
        usage = shutil.disk_usage(ROOT)
        return int(usage.free)
    except Exception:
        return None


def is_termux() -> bool:
    prefix = os.environ.get("PREFIX", "")
    return "com.termux" in prefix or Path("/data/data/com.termux/files/usr").exists()


def in_proot() -> bool:
    # proot-distro usually sets these or mounts /data/data/com.termux differently.
    return bool(os.environ.get("PROOT_DISTRO") or os.environ.get("PROOT_TMP_DIR")) or (
        Path("/etc/os-release").exists() and not is_termux()
    )


def detect_agent() -> dict:
    candidates = [
        ("agent", ["agent", "--version"]),
        ("aider", ["aider", "--version"]),
        ("codex", ["codex", "--version"]),
        ("opencode", ["opencode", "--version"]),
    ]
    for name, cmd in candidates:
        path = shutil.which(cmd[0])
        if not path:
            continue
        version = None
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=5)
            out = (proc.stdout or proc.stderr or "").strip().splitlines()
            version = out[0][:120] if out else None
        except Exception:
            version = None
        return {"installed": True, "name": name, "path": path, "version": version}
    return {"installed": False, "name": None, "path": None, "version": None}


def provider_status() -> dict:
    if os.environ.get("OLLAMA_HOST"):
        return {
            "mode": "ollama",
            "model": os.environ.get("OLLAMA_MODEL", "llama3.2"),
            "base_url": os.environ.get("OLLAMA_HOST"),
            "configured": True,
        }
    key = os.environ.get("OPENAI_API_KEY")
    if key:
        return {
            "mode": "openai-compatible",
            "model": os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
            "base_url": os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            "configured": True,
        }
    return {
        "mode": "demo",
        "model": "demo-echo",
        "base_url": None,
        "configured": False,
    }


def system_status() -> dict:
    agent = detect_agent()
    free = storage_free_bytes()
    return {
        "status": "ok",
        "timestamp": utc_now(),
        "host": os.environ.get("HOST", "127.0.0.1"),
        "port": int(os.environ.get("PORT", "3773")),
        "termux": is_termux(),
        "proot": in_proot(),
        "agent": agent,
        "provider": provider_status(),
        "storage_free_bytes": free,
        "storage_free_gb": round(free / (1024 ** 3), 2) if free is not None else None,
        "sessions": len(SESSIONS),
    }


def _http_json(method: str, url: str, payload: dict, headers: dict, timeout: int = 60) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urlrequest.Request(url, data=data, method=method)
    for k, v in headers.items():
        req.add_header(k, v)
    with urlrequest.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8", errors="replace")
    return json.loads(body) if body else {}


def _build_messages(session: dict, user_text: str) -> list[dict]:
    msgs = [{"role": "system", "content": "You are a helpful coding assistant running locally. Be concise and practical."}]
    for m in session.get("messages", [])[-20:]:
        role = m.get("role")
        if role in ("user", "assistant", "system"):
            msgs.append({"role": role, "content": str(m.get("content", ""))})
    msgs.append({"role": "user", "content": user_text})
    return msgs


def generate_reply(session: dict, user_text: str) -> tuple[str, dict]:
    """Return (reply, meta). Never raises secrets; errors are redacted."""
    provider = provider_status()
    if provider["mode"] == "demo":
        reply = (
            "[demo model — add a key for real answers]\n\n"
            "I can see your message locally, but no API key or Ollama host is configured.\n\n"
            f"You said: {user_text.strip()[:500]}\n\n"
            "To get real answers: copy .env.example to .env, set OPENAI_API_KEY (or OLLAMA_HOST), "
            "then restart the server."
        )
        return reply, {"provider": provider, "demo": True}

    if provider["mode"] == "ollama":
        host = os.environ.get("OLLAMA_HOST", "").rstrip("/")
        model = os.environ.get("OLLAMA_MODEL", "llama3.2")
        url = host + "/api/chat"
        payload = {"model": model, "messages": _build_messages(session, user_text), "stream": False}
        try:
            data = _http_json("POST", url, payload, {"Content-Type": "application/json"}, timeout=120)
            msg = (data.get("message") or {}).get("content")
            if not msg:
                msg = "(empty response from Ollama)"
            return str(msg), {"provider": provider, "demo": False}
        except Exception as e:
            return f"Error talking to Ollama: {redact(e)}", {"provider": provider, "demo": False, "error": True}

    # OpenAI-compatible
    base = os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("OPENAI_MODEL", "gpt-4o-mini")
    key = os.environ.get("OPENAI_API_KEY", "")
    url = base + "/chat/completions"
    payload = {"model": model, "messages": _build_messages(session, user_text), "temperature": 0.2}
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {key}"}
    try:
        data = _http_json("POST", url, payload, headers, timeout=120)
        choices = data.get("choices") or []
        msg = (((choices[0] or {}).get("message") or {}).get("content")) if choices else None
        if not msg:
            msg = "(empty response from model provider)"
        return str(msg), {"provider": provider, "demo": False}
    except urlerror.HTTPError as e:
        body = ""
        try:
            body = e.read().decode("utf-8", errors="replace")[:300]
        except Exception:
            body = ""
        detail = redact(body) if body else redact(e)
        return f"Error from model provider ({e.code}): {detail}", {"provider": provider, "demo": False, "error": True}
    except Exception as e:
        return f"Error talking to model provider: {redact(e)}", {"provider": provider, "demo": False, "error": True}


def read_json_body(handler: BaseHTTPRequestHandler) -> dict:
    length = int(handler.headers.get("Content-Length", "0") or "0")
    if length < 0 or length > 2_000_000:
        raise ValueError("request body too large")
    raw = handler.rfile.read(length) if length else b""
    if not raw:
        return {}
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("JSON body must be an object")
    return data


class Handler(BaseHTTPRequestHandler):
    server_version = "termux-ai-lab/0.1"

    def log_message(self, fmt: str, *args) -> None:  # noqa: A003
        log.info("%s - %s", self.address_string(), redact(fmt % args))

    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_bytes(self, status: int, body: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _auth_ok(self) -> bool:
        token = os.environ.get("PAIR_TOKEN", "")
        if not token:
            return True
        supplied = self.headers.get("X-Pair-Token", "")
        if not supplied:
            auth = self.headers.get("Authorization", "")
            if auth.lower().startswith("bearer "):
                supplied = auth[7:].strip()
        return secrets.compare_digest(supplied, token)

    def _require_auth(self) -> bool:
        if self._auth_ok():
            return True
        self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized", "hint": "Provide X-Pair-Token"})
        return False

    def _serve_static(self, path: str) -> None:
        rel = "index.html" if path == "/" else path.lstrip("/")
        # prevent traversal
        target = (WEB_DIR / rel).resolve()
        if WEB_DIR.resolve() not in target.parents and target != WEB_DIR.resolve():
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "forbidden"})
            return
        if target.is_dir():
            target = target / "index.html"
        if not target.exists() or not target.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
            return
        ctype = "text/plain; charset=utf-8"
        if target.suffix == ".html":
            ctype = "text/html; charset=utf-8"
        elif target.suffix == ".css":
            ctype = "text/css; charset=utf-8"
        elif target.suffix == ".js":
            ctype = "text/javascript; charset=utf-8"
        elif target.suffix == ".svg":
            ctype = "image/svg+xml"
        self._send_bytes(HTTPStatus.OK, target.read_bytes(), ctype)

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/healthz":
            return self._send_json(HTTPStatus.OK, {"status": "ok", "timestamp": utc_now()})
        if path == "/status":
            if not self._require_auth():
                return
            return self._send_json(HTTPStatus.OK, system_status())
        if path == "/sessions":
            if not self._require_auth():
                return
            return self._send_json(HTTPStatus.OK, {"sessions": list_sessions()})
        if path.startswith("/sessions/"):
            if not self._require_auth():
                return
            sid = path.rsplit("/", 1)[-1]
            s = get_session(sid)
            if not s:
                return self._send_json(HTTPStatus.NOT_FOUND, {"error": "session not found"})
            return self._send_json(HTTPStatus.OK, s)
        if path == "/" or not path.startswith("/api/"):
            # Static UI / assets
            return self._serve_static(path)
        return self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path not in ("/sessions", "/chat"):
            return self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})
        if not self._require_auth():
            return
        try:
            body = read_json_body(self)
        except Exception as e:
            return self._send_json(HTTPStatus.BAD_REQUEST, {"error": redact(e)})
        if path == "/sessions":
            title = str(body.get("title") or "New chat")
            s = new_session(title)
            return self._send_json(HTTPStatus.CREATED, {"session": {"id": s["id"], "title": s["title"], "created_at": s["created_at"], "updated_at": s["updated_at"], "message_count": 0}})
        # /chat
        message = str(body.get("message") or "").strip()
        sid = str(body.get("session_id") or "").strip()
        want_stream = bool(body.get("stream")) or "text/event-stream" in (self.headers.get("Accept") or "")
        if not message:
            return self._send_json(HTTPStatus.BAD_REQUEST, {"error": "message is required"})
        if not sid:
            s = new_session()
            sid = s["id"]
        session = get_session(sid)
        if not session:
            return self._send_json(HTTPStatus.NOT_FOUND, {"error": "session not found"})
        append_message(sid, "user", message)
        session = get_session(sid) or {"messages": []}
        reply, meta = generate_reply(session, message)
        append_message(sid, "assistant", reply)
        updated = get_session(sid)
        payload = {
            "session_id": sid,
            "reply": reply,
            "provider": meta.get("provider"),
            "demo": meta.get("demo", False),
            "session": {
                "id": sid,
                "title": (updated or {}).get("title"),
                "updated_at": (updated or {}).get("updated_at"),
                "message_count": len((updated or {}).get("messages", [])),
            },
        }
        if not want_stream:
            return self._send_json(HTTPStatus.OK, payload)
        # SSE stream (chunks the reply so the UI can render progressively).
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        def emit(obj):
            data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.wfile.write(b"data: " + data + b"\n\n")
            self.wfile.flush()
        emit({"type":"start","session_id":sid,"provider":meta.get("provider"),"demo":meta.get("demo", False)})
        chunk = 48
        for i in range(0, len(reply), chunk):
            emit({"type":"delta","delta": reply[i:i+chunk]})
        emit({"type":"done", **payload})
        return


def run() -> None:
    load_dotenv(ROOT / ".env")
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "3773"))
    setup_logging(os.environ.get("LOG_LEVEL", "INFO"))
    if not os.environ.get("PAIR_TOKEN"):
        # fresh random token each start unless user pins one
        os.environ["PAIR_TOKEN"] = secrets.token_urlsafe(18)
    load_sessions()
    server = ThreadingHTTPServer((host, port), Handler)
    log.info("termux-ai-lab listening on http://%s:%s", host, port)
    log.info("pairing token (keep private): %s", os.environ["PAIR_TOKEN"])
    log.info("provider mode: %s", provider_status().get("mode"))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        log.info("server stopped")


if __name__ == "__main__":
    run()
