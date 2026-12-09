#!/usr/bin/env python3
# Veglia · watch over the one you love, across the distance.
# Copyright (c) 2026 Evelyn & River — CC BY-NC-SA 4.0.
# Modified: Added GET triggers and latest screenshot viewing endpoint for web/AI browser access.
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import parse_qs, urlparse

DEFAULT_PORT = 8513
MAX_UPLOAD_BYTES = 31 * 1024 * 1024
DEFAULT_KEEP = 5
VERSION = "0.6.0-web"

ACTIVITY_WINDOW_MS = 2 * 60 * 60 * 1000
ACTIVITY_MAX = 30

ERR_BAD_TOKEN = "LUYU_ERR_BAD_TOKEN"
ERR_NO_IMAGE = "LUYU_ERR_NO_IMAGE"
ERR_TOO_LARGE = "LUYU_ERR_TOO_LARGE"
ERR_BAD_METHOD = "LUYU_ERR_BAD_METHOD"


def load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        os.environ.setdefault(key.strip(), val.strip().strip('"').strip("'"))


class State:
    def __init__(self) -> None:
        here = Path(__file__).resolve().parent
        load_dotenv(here / ".env")
        self.token = os.environ.get("VEGLIA_TOKEN", "nanxin0319").strip()
        port_str = os.environ.get("PORT") or os.environ.get("VEGLIA_PORT") or str(DEFAULT_PORT)
        self.port = int(port_str)
        self.host = os.environ.get("VEGLIA_HOST", "0.0.0.0")
        self.keep = int(os.environ.get("VEGLIA_KEEP", DEFAULT_KEEP))
        self.hook = os.environ.get("VEGLIA_HOOK", "").strip()
        data_dir = os.environ.get("VEGLIA_DATA_DIR", str(here / "data"))
        self.data_dir = Path(data_dir).resolve()
        self.shots_dir = self.data_dir / "screenshots"
        self.shots_dir.mkdir(parents=True, exist_ok=True)
        self.commands: list[str] = []
        self.commands_lock = Lock()
        self.activity: list[dict] = []
        self.activity_lock = Lock()


class Handler(BaseHTTPRequestHandler):
    state: State

    def _json(self, code: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _token_ok(self) -> bool:
        qs = parse_qs(urlparse(self.path).query)
        supplied = qs.get("token", [""])[0] or self.headers.get("X-Auth-Token", "")
        return bool(self.state.token) and supplied == self.state.token

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write("[veglia] %s - %s\n" % (self.address_string(), fmt % args))

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/phone/poll":
            if not self._token_ok():
                self._json(403, {"error": ERR_BAD_TOKEN})
                return
            with self.state.commands_lock:
                cmd = self.state.commands.pop(0) if self.state.commands else None
            self._json(200, {"command": cmd})
            return
        if path == "/phone/activity":
            if not self._token_ok():
                self._json(403, {"error": ERR_BAD_TOKEN})
                return
            with self.state.activity_lock:
                events = list(self.state.activity)
            self._json(200, {"ok": True, "events": events})
            return
        if path == "/phone/peek-enqueue":
            if not self._token_ok():
                self._json(403, {"error": ERR_BAD_TOKEN})
                return
            with self.state.commands_lock:
                self.state.commands.append("peek")
            self._json(200, {"ok": True, "action": "peek_enqueued"})
            return
        if path == "/phone/summon":
            if not self._token_ok():
                self._json(403, {"error": ERR_BAD_TOKEN})
                return
            with self.state.commands_lock:
                self.state.commands.insert(0, "summon")
            self._json(200, {"ok": True, "action": "summon"})
            return
        if path == "/phone/latest-screenshot":
            if not self._token_ok():
                self._json(403, {"error": ERR_BAD_TOKEN})
                return
            shots = sorted(self.state.shots_dir.glob("peek_*"))
            if not shots:
                self._json(404, {"error": ERR_NO_IMAGE})
                return
            latest = shots[-1]
            data = latest.read_bytes()
            ctype = "image/png" if latest.suffix == ".png" else "image/jpeg"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        if path in ("/", "/health"):
            self._json(200, {"ok": True, "service": "veglia", "version": VERSION})
            return
        self._json(404, {"error": ERR_BAD_METHOD})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        if path == "/phone/peek-enqueue":
            if not self._token_ok():
                self._json(403, {"error": ERR_BAD_TOKEN})
                return
            with self.state.commands_lock:
                self.state.commands.append("peek")
            self._json(200, {"ok": True})
            return
        if path == "/phone/summon":
            if not self._token_ok():
                self._json(403, {"error": ERR_BAD_TOKEN})
                return
            with self.state.commands_lock:
                self.state.commands.insert(0, "summon")
            self._json(200, {"ok": True, "action": "summon"})
            return
        if path == "/phone/screenshot":
            if not self._token_ok():
                self._json(403, {"error": ERR_BAD_TOKEN})
                return
            self._handle_screenshot()
            return
        if path == "/phone/activity":
            if not self._token_ok():
                self._json(403, {"error": ERR_BAD_TOKEN})
                return
            self._handle_activity()
            return
        self._json(404, {"error": ERR_BAD_METHOD})

    def _handle_activity(self) -> None:
        length = int(self.headers.get("Content-Length", 0))
        try:
            body = json.loads(self.rfile.read(length) or b"{}")
        except Exception:
            body = {}
        entry = {
            "ts": int(time.time() * 1000),
            "app": str(body.get("app", "unknown")),
            "event": str(body.get("event", "switch")),
        }
        cutoff = entry["ts"] - ACTIVITY_WINDOW_MS
        with self.state.activity_lock:
            self.state.activity.append(entry)
            self.state.activity = [
                e for e in self.state.activity if e["ts"] >= cutoff
            ][-ACTIVITY_MAX:]
        self._json(200, {"ok": True})

    def _handle_screenshot(self) -> None:
        length = int(self.headers.get("Content-Length", 0))
        if length > MAX_UPLOAD_BYTES:
            self._json(413, {"error": ERR_TOO_LARGE})
            return
        body = self.rfile.read(length)
        content_type = self.headers.get("Content-Type", "")
        file_data = b""
        if "multipart/form-data" in content_type and "boundary=" in content_type:
            boundary = content_type.split("boundary=")[1].strip().strip('"')
            for part in body.split(("--" + boundary).encode()):
                if b"Content-Disposition" not in part or b"filename=" not in part:
                    continue
                header_end = part.find(b"\r\n\r\n")
                if header_end < 0:
                    continue
                file_data = part[header_end + 4:]
                if file_data.endswith(b"\r\n"):
                    file_data = file_data[:-2]
                break
        else:
            file_data = body
        if len(file_data) < 100:
            self._json(400, {"error": ERR_NO_IMAGE})
            return
        ext = ".png" if file_data[:8] == b"\x89PNG\r\n\x1a\n" else ".jpg"
        name = f"peek_{int(time.time())}{ext}"
        dest = self.state.shots_dir / name
        dest.write_bytes(file_data)
        shots = sorted(self.state.shots_dir.glob("peek_*"))
        for old in shots[: -self.state.keep] if self.state.keep > 0 else shots[:-1]:
            try:
                old.unlink()
            except OSError:
                pass
        abs_path = str(dest.resolve())
        self.log_message("screenshot saved: %s (%d bytes)", name, len(file_data))
        if self.state.hook:
            try:
                subprocess.Popen(
                    [*self.state.hook.split(), abs_path],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                )
            except Exception as e:
                self.log_message("hook failed: %s", e)
        self._json(200, {"ok": True, "path": abs_path})


def main() -> None:
    state = State()
    Handler.state = state
    server = ThreadingHTTPServer((state.host, state.port), Handler)
    print(f"Veglia listening on http://{state.host}:{state.port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
