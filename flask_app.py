#!/usr/bin/env python3
# Veglia · PythonAnywhere WSGI & Flask adapter
# Copyright (c) 2026 Evelyn & River — CC BY-NC-SA 4.0.
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from threading import Lock
from flask import Flask, request, jsonify, send_file

app = Flask(__name__)

DEFAULT_KEEP = 5
VERSION = "0.6.0-pa"
ACTIVITY_WINDOW_MS = 2 * 60 * 60 * 1000
ACTIVITY_MAX = 30

TOKEN = os.environ.get("VEGLIA_TOKEN", "nanxin0319").strip()
HERE = Path(__file__).resolve().parent
SHOTS_DIR = HERE / "data" / "screenshots"
SHOTS_DIR.mkdir(parents=True, exist_ok=True)

commands: list[str] = []
commands_lock = Lock()
activity: list[dict] = []
activity_lock = Lock()


def token_ok() -> bool:
    supplied = request.args.get("token", "") or request.headers.get("X-Auth-Token", "")
    return bool(TOKEN) and supplied == TOKEN


@app.route("/", methods=["GET"])
@app.route("/health", methods=["GET"])
def health():
    return jsonify({"ok": True, "service": "veglia", "version": VERSION})


@app.route("/phone/poll", methods=["GET"])
def poll():
    if not token_ok():
        return jsonify({"error": "LUYU_ERR_BAD_TOKEN"}), 403
    with commands_lock:
        cmd = commands.pop(0) if commands else None
    return jsonify({"command": cmd})


@app.route("/phone/activity", methods=["GET", "POST"])
def handle_activity():
    if not token_ok():
        return jsonify({"error": "LUYU_ERR_BAD_TOKEN"}), 403
    if request.method == "GET":
        with activity_lock:
            events = list(activity)
        return jsonify({"ok": True, "events": events})
    body = request.get_json(silent=True) or {}
    entry = {
        "ts": int(time.time() * 1000),
        "app": str(body.get("app", "unknown")),
        "event": str(body.get("event", "switch")),
    }
    cutoff = entry["ts"] - ACTIVITY_WINDOW_MS
    with activity_lock:
        activity.append(entry)
        activity[:] = [e for e in activity if e["ts"] >= cutoff][-ACTIVITY_MAX:]
    return jsonify({"ok": True})


@app.route("/phone/peek-enqueue", methods=["GET", "POST"])
def peek_enqueue():
    if not token_ok():
        return jsonify({"error": "LUYU_ERR_BAD_TOKEN"}), 403
    with commands_lock:
        commands.append("peek")
    return jsonify({"ok": True, "action": "peek_enqueued"})


@app.route("/phone/summon", methods=["GET", "POST"])
def summon():
    if not token_ok():
        return jsonify({"error": "LUYU_ERR_BAD_TOKEN"}), 403
    with commands_lock:
        commands.insert(0, "summon")
    return jsonify({"ok": True, "action": "summon"})


@app.route("/phone/screenshot", methods=["POST"])
def screenshot():
    if not token_ok():
        return jsonify({"error": "LUYU_ERR_BAD_TOKEN"}), 403
    file_data = b""
    if "file" in request.files:
        file_data = request.files["file"].read()
    elif request.files:
        first_key = next(iter(request.files))
        file_data = request.files[first_key].read()
    else:
        file_data = request.get_data()
    if len(file_data) < 100:
        return jsonify({"error": "LUYU_ERR_NO_IMAGE"}), 400
    ext = ".png" if file_data[:8] == b"\x89PNG\r\n\x1a\n" else ".jpg"
    name = f"peek_{int(time.time())}{ext}"
    dest = SHOTS_DIR / name
    dest.write_bytes(file_data)
    shots = sorted(SHOTS_DIR.glob("peek_*"))
    for old in shots[:-DEFAULT_KEEP]:
        try:
            old.unlink()
        except OSError:
            pass
    return jsonify({"ok": True, "path": str(dest.resolve())})


@app.route("/phone/latest-screenshot", methods=["GET"])
def latest_screenshot():
    if not token_ok():
        return jsonify({"error": "LUYU_ERR_BAD_TOKEN"}), 403
    shots = sorted(SHOTS_DIR.glob("peek_*"))
    if not shots:
        return jsonify({"error": "LUYU_ERR_NO_IMAGE"}), 404
    latest = shots[-1]
    mimetype = "image/png" if latest.suffix == ".png" else "image/jpeg"
    return send_file(latest, mimetype=mimetype)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8513)
