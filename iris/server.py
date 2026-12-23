"""Authenticated loopback HTTP API for the overlay and other local clients.

- Binds 127.0.0.1 only. Never expose this publicly (spec 20/21).
- Every request needs header X-Iris-Token matching data/token (generated per install, ACL'd to user profile).
- /stop is handled before any queued work and does not depend on the model.
"""
from __future__ import annotations

import hmac
import json
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .config import DATA_DIR
from .engine import Engine

TOKEN_PATH = DATA_DIR / "token"
MAX_BODY = 16 * 1024


def get_token(path: Path = TOKEN_PATH) -> str:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(secrets.token_urlsafe(32), encoding="utf-8")
    return path.read_text(encoding="utf-8").strip()


def make_handler(engine: Engine, token: str):
    class H(BaseHTTPRequestHandler):
        server_version = "Iris/0.1"

        def log_message(self, *a):  # keep console quiet; audit log holds actions
            pass

        def _send(self, code: int, obj) -> None:
            body = json.dumps(obj, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(body)
            except ConnectionError:
                pass   # client gave up waiting (e.g. a 2 s status poll); nothing to do

        def _stream(self, text: str, source: str) -> None:
            """NDJSON: {"delta": "..."} lines while the answer is generated ({"status": "searching"} while it looks
            something up online), then {"done": true, ...reply}.
            If the client disconnects (e.g. the owner interrupted), generation is cancelled."""
            self.send_response(200)
            self.send_header("Content-Type", "application/x-ndjson")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.close_connection = True

            def line(obj) -> None:
                self.wfile.write((json.dumps(obj, default=str) + "\n").encode())
                self.wfile.flush()

            def status(s) -> None:
                try:
                    line({"status": s})
                except OSError:
                    pass                  # the client went away; keep going (a desktop task may be mid-step)
            r = engine.handle(text, source=source, on_delta=lambda d: line({"delta": d}), on_status=status)
            try:
                line({"done": True, **{k: v for k, v in r.items() if k != "evidence"}})
            except OSError:
                pass

        def _authed(self) -> bool:
            if self.client_address[0] != "127.0.0.1":
                return False
            got = self.headers.get("X-Iris-Token", "")
            return hmac.compare_digest(got.encode(), token.encode())

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_BODY:
                raise ValueError("body too large")
            data = json.loads(self.rfile.read(n) or b"{}")
            if not isinstance(data, dict):
                raise ValueError("body must be a JSON object")
            return data

        def do_GET(self):
            if not self._authed():
                return self._send(401, {"error": "unauthorized"})
            path, _, qs = self.path.partition("?")
            if path == "/state":
                return self._send(200, engine.state())
            if path == "/briefing":
                return self._send(200, engine.briefing())
            if path == "/events":
                since = 0
                for part in qs.split("&"):
                    if part.startswith("since="):
                        since = int(part[6:] or 0)
                return self._send(200, engine.events_since(since))
            if path == "/memory":
                return self._send(200, engine.memory.all_live())
            if path == "/tasks":
                return self._send(200, engine.tasks.list())
            if path == "/audit":
                return self._send(200, engine.store.query("SELECT * FROM audit ORDER BY id DESC LIMIT 100"))
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            if not self._authed():
                return self._send(401, {"error": "unauthorized"})
            try:
                body = self._body()
            except (ValueError, json.JSONDecodeError) as e:
                return self._send(400, {"error": str(e)})
            if self.path == "/stop":
                return self._send(200, engine.handle("emergency stop", source="owner.ui"))
            if self.path == "/command":
                text = body.get("text")
                source = body.get("source", "owner.text")
                if not isinstance(text, str) or not text.strip():
                    return self._send(400, {"error": "text required"})
                if source not in ("owner.text", "owner.voice", "owner.ui"):
                    source = "untrusted.client"
                if body.get("stream"):
                    return self._stream(text[:2000], source)
                return self._send(200, engine.handle(text[:2000], source=source))
            if self.path == "/reset":
                engine.reset_conversation(str(body.get("channel", "chat")))
                return self._send(200, {"ok": True})
            if self.path == "/voice":
                st = body.get("state")
                if st not in ("listening", "thinking", "speaking", "stopped"):
                    return self._send(400, {"error": "bad state"})
                extra = {k: str(v)[:200] for k, v in body.items() if k in ("tier", "stt", "tts", "heard")}
                engine.voice_heartbeat(st, **extra)
                return self._send(200, {"ok": True})
            if self.path == "/approve":
                return self._send(200, engine.approve_pending("owner.ui"))
            return self._send(404, {"error": "not found"})

    return H


def serve(engine: Engine | None = None, port: int | None = None) -> ThreadingHTTPServer:
    engine = engine or Engine()
    token = get_token()
    httpd = ThreadingHTTPServer(("127.0.0.1", port or engine.cfg.SERVER_PORT), make_handler(engine, token))
    httpd.daemon_threads = True
    return httpd


def run_forever() -> None:
    engine = Engine()
    httpd = serve(engine)
    engine.emit("startup", services=engine.briefing()["services"])

    def keep_warm() -> None:
        # Load the model and keep it loaded for as long as Iris runs. Ollama can start late after boot
        # (measured: 26 min after login once) or restart and drop the model, so this never gives up.
        while True:
            if engine.model.available()[0] and not engine.model.loaded():
                engine.model.warm()
            time.sleep(30)
    threading.Thread(target=keep_warm, daemon=True).start()
    print(f"Iris core listening on http://127.0.0.1:{httpd.server_address[1]}", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
