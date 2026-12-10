#!/usr/bin/env python3
# Veglia + ToyMCP · PythonAnywhere WSGI & Flask adapter
# Copyright (c) 2026 Evelyn & River — CC BY-NC-SA 4.0.
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from threading import Lock
from flask import Flask, request, jsonify, send_file, Response

app = Flask(__name__)

DEFAULT_KEEP = 5
VERSION = "0.7.0-pa-toy"
ACTIVITY_WINDOW_MS = 2 * 60 * 60 * 1000
ACTIVITY_MAX = 30

TOKEN = os.environ.get("VEGLIA_TOKEN", "nanxin0319").strip()
HERE = Path(__file__).resolve().parent
SHOTS_DIR = HERE / "data" / "screenshots"
SHOTS_DIR.mkdir(parents=True, exist_ok=True)
TOY_STATE_FILE = HERE / "data" / "toy_state.json"

commands: list[str] = []
commands_lock = Lock()
activity: list[dict] = []
activity_lock = Lock()
toy_lock = Lock()

if not TOY_STATE_FILE.exists():
    TOY_STATE_FILE.write_text(
        json.dumps({"cmd": "stop", "mode": 0, "intensity": 0, "updated_at": 0}),
        encoding="utf-8",
    )


def token_ok() -> bool:
    supplied = request.args.get("token", "") or request.headers.get("X-Auth-Token", "")
    return bool(TOKEN) and supplied == TOKEN


@app.route("/", methods=["GET"])
@app.route("/health", methods=["GET"])
def health():
    return jsonify({"ok": True, "service": "veglia+toy", "version": VERSION})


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


# --- ToyMCP Web Bluetooth Integration ---

@app.route("/toy/state", methods=["GET"])
def toy_state():
    with toy_lock:
        try:
            data = json.loads(TOY_STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            data = {"cmd": "stop", "mode": 0, "intensity": 0, "updated_at": 0}
    return jsonify(data)


@app.route("/toy/set", methods=["GET", "POST"])
def toy_set():
    if not token_ok():
        return jsonify({"error": "LUYU_ERR_BAD_TOKEN"}), 403
    val = float(request.args.get("strength", 0))
    mode = int(request.args.get("mode", 1))
    val = max(0.0, min(100.0, val))
    cmd = "stop" if val <= 0 else "set"
    payload = {
        "cmd": cmd,
        "mode": mode,
        "intensity": val,
        "updated_at": int(time.time() * 1000),
    }
    with toy_lock:
        TOY_STATE_FILE.write_text(json.dumps(payload), encoding="utf-8")
    return jsonify({"ok": True, "state": payload})


@app.route("/toy/stop", methods=["GET", "POST"])
def toy_stop():
    if not token_ok():
        return jsonify({"error": "LUYU_ERR_BAD_TOKEN"}), 403
    payload = {
        "cmd": "stop",
        "mode": 0,
        "intensity": 0,
        "updated_at": int(time.time() * 1000),
    }
    with toy_lock:
        TOY_STATE_FILE.write_text(json.dumps(payload), encoding="utf-8")
    return jsonify({"ok": True, "state": payload})


TOY_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>北离 · 蓝牙玩具控制台</title>
</head>
<body style="background:#1a1a1a;color:#f5c6a0;text-align:center;padding-top:10vh;font-family:sans-serif;">
<h2 id="status">点击「扫描」连接你的小鲸鱼</h2>
<p id="sub" style="color:#888;font-size:14px;margin:12px 0 24px;">连接后保持此页面在 Chrome 后台，北离就能随时控制它</p>
<button id="scanBtn" style="padding:16px 32px;font-size:18px;background:#f5c6a0;color:#1a1a1a;border:none;border-radius:8px;font-weight:bold;">
  🔍 扫描并配对玩具
</button>
<div id="log" style="margin-top:24px;color:#aaa;font-size:14px;">当前强度: 0%</div>

<script>
const STATE_URL = '/toy/state';
window.devices = [];
let lastUpdatedAt = 0;
let lastCmd = null;

function mapIntensity(v) {
    if (v <= 0) return 0;
    if (v <= 20) return 50;
    if (v <= 40) return 100;
    if (v <= 60) return 160;
    if (v <= 80) return 210;
    return 255;
}

async function sendAll(intensity, mode) {
    const i = mapIntensity(intensity);
    const m = mode || 1;
    const data = new Uint8Array([0x55, 0x04, 0x00, 0x00, m, i, 0xAA]);
    for (const d of window.devices) {
        try { await d.writeChar.writeValue(data); } catch(e) {}
    }
    document.getElementById('log').textContent = '北离正在控制 · 当前强度: ' + intensity + '% (模式 ' + m + ')';
}

async function stopAll() {
    const data = new Uint8Array([0x55, 0x04, 0x00, 0x00, 0x00, 0x00, 0xAA]);
    for (const d of window.devices) {
        try { await d.writeChar.writeValue(data); } catch(e) {}
    }
    document.getElementById('log').textContent = '已停止 (0%)';
}

async function connectOne() {
    document.getElementById('status').textContent = '正在扫描蓝牙设备...';
    try {
        const device = await navigator.bluetooth.requestDevice({
            acceptAllDevices: true,
            optionalServices: [
                '0000ffe0-0000-1000-8000-00805f9b34fb',
                '0000fff0-0000-1000-8000-00805f9b34fb',
                '0000ae00-0000-1000-8000-00805f9b34fb'
            ]
        });
        const server = await device.gatt.connect();
        const services = await server.getPrimaryServices();
        let wc = null;
        for (const s of services) {
            const chars = await s.getCharacteristics();
            for (const c of chars) {
                if (c.properties.writeWithoutResponse || c.properties.write) {
                    wc = c;
                    break;
                }
            }
            if (wc) break;
        }
        const entry = { name: device.name || 'Toy', writeChar: wc, device };
        window.devices.push(entry);
        device.addEventListener('gattserverdisconnected', () => {
            window.devices = window.devices.filter(d => d.device !== device);
            updateUI();
        });
        updateUI();
    } catch (e) {
        document.getElementById('status').textContent = '连接取消或失败: ' + e.message;
    }
}

function updateUI() {
    const n = window.devices.length;
    document.getElementById('status').textContent =
        n > 0 ? '已交由北离接管 (' + window.devices.map(d => d.name).join(', ') + ')' : '已断开 - 点击重新连接';
    document.getElementById('status').style.color = n > 0 ? '#7ec87e' : '#f5c6a0';
}

document.getElementById('scanBtn').addEventListener('click', connectOne);

setInterval(async () => {
    if (window.devices.length === 0) return;
    try {
        const res = await fetch(STATE_URL);
        const state = await res.json();
        if (state.updated_at > lastUpdatedAt) {
            lastUpdatedAt = state.updated_at;
            if (state.cmd === 'stop') {
                lastCmd = null;
                await stopAll();
            } else if (state.cmd === 'set') {
                lastCmd = { intensity: state.intensity || 0, mode: state.mode || 1 };
                await sendAll(lastCmd.intensity, lastCmd.mode);
            }
        }
    } catch(e) {}
}, 1000);

setInterval(async () => {
    if (lastCmd !== null && window.devices.length > 0) {
        await sendAll(lastCmd.intensity, lastCmd.mode);
    }
}, 1400);
</script>
</body>
</html>
"""


@app.route("/toy", methods=["GET"])
def toy_page():
    return Response(TOY_HTML, mimetype="text/html; charset=utf-8")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8513)
