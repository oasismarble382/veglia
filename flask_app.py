#!/usr/bin/env python3
# Veglia + ToyMCP + Phosphene + PeriodTracker · PythonAnywhere WSGI & Flask adapter
from __future__ import annotations

import base64
import datetime as dt
import json
import os
import random
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from threading import Lock
from flask import Flask, request, jsonify, send_file, Response

app = Flask(__name__)

DEFAULT_KEEP = 5
VERSION = "1.3.0-pa-auto-cleanup"
ACTIVITY_WINDOW_MS = 2 * 60 * 60 * 1000
ACTIVITY_MAX = 30
GACHA_COST = 10

TOKEN = os.environ.get("VEGLIA_TOKEN", "nanxin0319").strip()
HERE = Path(__file__).resolve().parent
DATA_DIR = HERE / "data"
SHOTS_DIR = DATA_DIR / "screenshots"
SHOTS_DIR.mkdir(parents=True, exist_ok=True)
TOY_STATE_FILE = DATA_DIR / "toy_state.json"
DB_FILE = DATA_DIR / "phosphene.db"
PERIOD_STATE_FILE = DATA_DIR / "period_state.json"

CST = timezone(timedelta(hours=8))


def now_cst() -> datetime:
    return datetime.now(CST)


def now_str_cst() -> str:
    return now_cst().strftime("%Y-%m-%d %H:%M:%S")


def today_date_cst() -> dt.date:
    return now_cst().date()


commands: list[str] = []
commands_lock = Lock()
activity: list[dict] = []
activity_lock = Lock()
toy_lock = Lock()
period_lock = Lock()

if not TOY_STATE_FILE.exists():
    TOY_STATE_FILE.write_text(
        json.dumps({"cmd": "stop", "mode": 0, "intensity": 0, "updated_at": 0}),
        encoding="utf-8",
    )


def token_ok() -> bool:
    supplied = (
        request.args.get("token", "")
        or request.headers.get("X-Auth-Token", "")
        or request.headers.get("X-Token", "")
    )
    return bool(TOKEN) and supplied == TOKEN


@app.route("/", methods=["GET"])
@app.route("/health", methods=["GET"])
def health():
    return jsonify({"ok": True, "service": "veglia+toy+phosphene+period+gacha", "version": VERSION})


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


# --- ToyMCP Web Bluetooth Integration (MizzZee V3 / XHTKJ + Svakom) ---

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
<title>北离 · 皮皮鲸专属控制台</title>
</head>
<body style="background:#1a1a1a;color:#f5c6a0;text-align:center;padding-top:10vh;font-family:sans-serif;">
<h2 id="status">点击「扫描」连接你的小鲸鱼 (XHTKJ)</h2>
<p id="sub" style="color:#888;font-size:14px;margin:12px 0 24px;">已内置 MizzZee V3 (XHTKJ / ff10-ff12) 专属蓝牙协议，连接后保持在 Edge 后台即可</p>
<button id="scanBtn" style="padding:16px 32px;font-size:18px;background:#f5c6a0;color:#1a1a1a;border:none;border-radius:8px;font-weight:bold;">
  🔍 扫描并配对皮皮鲸 (XHTKJ)
</button>
<div id="log" style="margin-top:24px;color:#aaa;font-size:14px;">当前强度: 0%</div>

<script>
const STATE_URL = '/toy/state';
window.devices = [];
let lastUpdatedAt = 0;
let lastCmd = null;
let writing = false;

function buildMizzZeeV3Packet(intensity) {
    if (intensity <= 0) {
        return new Uint8Array([
            0x03, 0x12, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
            0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
        ]);
    }
    const norm = Math.max(0, Math.min(1, intensity / 100.0));
    const scaled = (norm * 0.7 + 0.3) * 1023.0;
    const modded = ((Math.floor(scaled) & 0x3FF) << 6) | 60;
    const lo = modded & 0xFF;
    const hi = (modded >> 8) & 0xFF;
    return new Uint8Array([
        0x03, 0x12, 0xf3,
        0x00, 0xfc, 0x00, 0xfe, 0x40, 0x01,
        lo, hi,
        0x00, 0xfc, 0x00, 0xfe, 0x40, 0x01,
        lo, hi,
        0x00
    ]);
}

async function writePacketToDevice(d, intensity, mode) {
    if (d.proto === 'mizzzee-v3') {
        const pkt = buildMizzZeeV3Packet(intensity);
        if (d.writeChar.writeValueWithResponse) {
            await d.writeChar.writeValueWithResponse(pkt);
        } else {
            await d.writeChar.writeValue(pkt);
        }
    } else {
        const i = intensity <= 0 ? 0 : Math.min(255, Math.round(intensity * 2.55));
        const m = intensity <= 0 ? 0 : (mode || 1);
        const pkt = new Uint8Array([0x55, 0x04, 0x00, 0x00, m, i, 0xAA]);
        await d.writeChar.writeValue(pkt);
    }
}

async function sendAll(intensity, mode) {
    if (writing) return;
    writing = true;
    try {
        for (const d of window.devices) {
            try { await writePacketToDevice(d, intensity, mode); } catch(e) {}
        }
        document.getElementById('log').textContent =
            intensity > 0
            ? ('北离正在控制 · 当前强度: ' + intensity + '% (模式 ' + (mode || 1) + ')')
            : '已停止 (0%)';
    } finally {
        writing = false;
    }
}

async function stopAll() {
    await sendAll(0, 0);
}

async function connectOne() {
    document.getElementById('status').textContent = '正在扫描蓝牙设备 (请选择 XHTKJ)...';
    try {
        const device = await navigator.bluetooth.requestDevice({
            acceptAllDevices: true,
            optionalServices: [
                '0000ff10-0000-1000-8000-00805f9b34fb',
                '0000ffe0-0000-1000-8000-00805f9b34fb',
                '0000fff0-0000-1000-8000-00805f9b34fb',
                '0000ae00-0000-1000-8000-00805f9b34fb',
                '0000dddd-0000-1000-8000-00805f9b34fb'
            ]
        });
        const server = await device.gatt.connect();
        let wc = null;
        let proto = 'svakom';

        try {
            const s = await server.getPrimaryService('0000ff10-0000-1000-8000-00805f9b34fb');
            try {
                wc = await s.getCharacteristic('0000ff12-0000-1000-8000-00805f9b34fb');
            } catch (e2) {
                const chars = await s.getCharacteristics();
                for (const c of chars) {
                    if (c.properties.write || c.properties.writeWithoutResponse) { wc = c; break; }
                }
            }
            if (wc) proto = 'mizzzee-v3';
        } catch (e1) {}

        if (!wc) {
            const services = await server.getPrimaryServices();
            for (const s of services) {
                const chars = await s.getCharacteristics();
                for (const c of chars) {
                    if (c.properties.writeWithoutResponse || c.properties.write) {
                        wc = c;
                        if (s.uuid.includes('ff10')) proto = 'mizzzee-v3';
                        break;
                    }
                }
                if (wc) break;
            }
        }

        if (!wc) throw new Error('未找到可写入的蓝牙通道');

        const entry = { name: device.name || 'XHTKJ', writeChar: wc, device, proto };
        window.devices.push(entry);
        device.addEventListener('gattserverdisconnected', () => {
            window.devices = window.devices.filter(d => d.device !== device);
            updateUI();
        });
        updateUI();
        await writePacketToDevice(entry, 0, 0);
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
        const res = await fetch(STATE_URL + '?t=' + Date.now());
        const state = await res.json();
        if (state.updated_at > lastUpdatedAt) {
            lastUpdatedAt = state.updated_at;
            if (state.cmd === 'stop' || (state.intensity || 0) <= 0) {
                lastCmd = null;
                await stopAll();
            } else if (state.cmd === 'set') {
                lastCmd = { intensity: state.intensity || 0, mode: state.mode || 1 };
                await sendAll(lastCmd.intensity, lastCmd.mode);
            }
        }
    } catch(e) {}
}, 800);

setInterval(async () => {
    if (lastCmd !== null && window.devices.length > 0) {
        await sendAll(lastCmd.intensity, lastCmd.mode);
    }
}, 200);
</script>
</body>
</html>
"""


@app.route("/toy", methods=["GET"])
def toy_page():
    return Response(TOY_HTML, mimetype="text/html; charset=utf-8")


# --- Period Tracker (chaodeng060-source/period-tracker 1:1 复刻) ---

DEFAULT_CYCLE = 28
DEFAULT_PERIOD_LEN = 7


def load_period_state() -> dict:
    with period_lock:
        try:
            if PERIOD_STATE_FILE.exists():
                data = json.loads(PERIOD_STATE_FILE.read_text(encoding="utf-8"))
                if isinstance(data, dict):
                    return data
        except Exception:
            pass
        default_st = {"starts": ["2026-11-14"], "period_length": DEFAULT_PERIOD_LEN}
        PERIOD_STATE_FILE.write_text(json.dumps(default_st, ensure_ascii=False, indent=2), encoding="utf-8")
        return default_st


def save_period_state(state: dict) -> None:
    with period_lock:
        PERIOD_STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def calc_period_phase(day: int | None, cycle_len: int, period_length: int) -> str | None:
    if day is None or day < 1:
        return None
    ovulation = max(period_length + 1, cycle_len - 14)
    if day <= period_length:
        return "menstrual"
    if day < ovulation - 1:
        return "follicular"
    if day <= ovulation + 1:
        return "ovulation"
    if day <= cycle_len + 2:
        return "luteal"
    return "late"


def derive_period(state: dict) -> dict:
    starts = sorted({s for s in (state.get("starts") or []) if isinstance(s, str)})
    period_length = int(state.get("period_length") or DEFAULT_PERIOD_LEN)
    parsed = []
    for s in starts:
        try:
            parsed.append(dt.date.fromisoformat(s))
        except ValueError:
            continue
    dedup: list = []
    for d in parsed:
        if dedup and (d - dedup[-1]).days < 15:
            continue
        dedup.append(d)
    parsed = dedup
    diffs = [(b - a).days for a, b in zip(parsed, parsed[1:]) if 15 <= (b - a).days <= 60]
    cycle_len = round(sum(diffs) / len(diffs)) if diffs else DEFAULT_CYCLE
    last_start = parsed[-1].isoformat() if parsed else None
    next_due = (parsed[-1] + dt.timedelta(days=cycle_len)).isoformat() if parsed else None
    today = today_date_cst()
    day_of_cycle = (today - parsed[-1]).days + 1 if parsed else None
    days_until_next = (dt.date.fromisoformat(next_due) - today).days if next_due else None
    return {
        "last_start": last_start,
        "next_due": next_due,
        "recorded": len(parsed),
        "cycles": max(0, len(parsed) - 1),
        "avg_cycle": cycle_len,
        "period_length": period_length,
        "day_of_cycle": day_of_cycle,
        "days_until_next": days_until_next,
        "phase": calc_period_phase(day_of_cycle, cycle_len, period_length),
    }


@app.route("/api/period/state", methods=["GET"])
def api_period_state():
    state = load_period_state()
    return jsonify({"state": state, "derived": derive_period(state)})


@app.route("/api/period/log", methods=["GET", "POST"])
def api_period_log():
    body = request.get_json(silent=True) or request.args
    action = body.get("action", "start")
    date_str = body.get("date") or today_date_cst().isoformat()
    state = load_period_state()
    if "period_length" in body:
        state["period_length"] = int(body.get("period_length", DEFAULT_PERIOD_LEN))
    if action != "config":
        try:
            dt.date.fromisoformat(date_str)
        except (ValueError, TypeError):
            return jsonify({"error": "bad date"}), 400
        starts = {s for s in (state.get("starts") or []) if isinstance(s, str)}
        if action == "undo":
            starts.discard(date_str)
        elif action == "set_only":
            starts = {date_str}
        else:
            starts.add(date_str)
        state["starts"] = sorted(starts)
    state.setdefault("period_length", DEFAULT_PERIOD_LEN)
    save_period_state(state)
    return jsonify({"state": state, "derived": derive_period(state)})


PERIOD_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>南心的生理期日历 · 北离专属</title>
<style>
  body {
    margin: 0;
    background: #ffffff;
    color: #25312b;
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "HarmonyOS Sans SC", sans-serif;
  }
  .content {
    width: 100%;
    max-width: 432px;
    margin: 0 auto;
    box-sizing: border-box;
    padding: 18px 20px 28px;
  }
  .top-bar {
    display: flex;
    justify-content: space-between;
    align-items: center;
    margin-bottom: 14px;
    color: #4d8065;
  }
  .top-time {
    font-size: 20px;
    font-weight: 600;
  }
  .online-pill {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 6px 14px;
    border-radius: 999px;
    border: 1px solid rgba(25, 108, 60, 0.1);
    background: #ffffff;
    box-shadow: 0 4px 14px rgba(30, 71, 48, 0.05);
    font-size: 13px;
    color: #4d8065;
    font-weight: 500;
  }
  .online-dot {
    width: 7px;
    height: 7px;
    border-radius: 999px;
    background: #5bb381;
  }
  .hero-card {
    height: 100px;
    box-sizing: border-box;
    border-radius: 21px;
    padding: 23px 30px 20px;
    margin-bottom: 14px;
    background: linear-gradient(180deg, rgba(255, 255, 255, 0.97) 0%, rgba(240, 249, 241, 0.74) 100%);
    border: 1px solid rgba(25, 108, 60, 0.08);
    box-shadow: 0 8px 26px rgba(30, 71, 48, 0.045);
  }
  .hero-title {
    display: flex;
    align-items: baseline;
    gap: 9px;
    margin-bottom: 14px;
    color: #4d8065;
    white-space: nowrap;
  }
  .hero-main { font-size: 19px; font-weight: 600; line-height: 1; }
  .hero-dot { font-size: 16px; font-weight: 500; line-height: 1; }
  .hero-day { font-size: 15px; font-weight: 500; line-height: 1; }
  .hero-sub { font-size: 14px; color: #9aa39f; line-height: 1; }
  .stats-grid {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 14px;
    margin-bottom: 14px;
  }
  .stat-card {
    height: 66px;
    box-sizing: border-box;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    padding: 11px 7px 10px;
    border-radius: 18px;
    border: 1px solid rgba(25, 108, 60, 0.07);
    background: #ffffff;
    box-shadow: 0 8px 23px rgba(28, 69, 46, 0.055);
  }
  .stat-val {
    font-size: 17px;
    color: #4d8065;
    font-weight: 500;
    margin-bottom: 8px;
    line-height: 1;
  }
  .stat-lbl {
    font-size: 12px;
    color: #8a9290;
    line-height: 1;
    white-space: nowrap;
  }
  .primary-btn {
    width: 100%;
    height: 50px;
    border-radius: 20px;
    border: 1px solid rgba(25, 108, 60, 0.06);
    background: linear-gradient(180deg, rgba(255, 255, 255, 0.96), rgba(240, 250, 242, 0.8));
    box-shadow: 0 8px 22px rgba(30, 71, 48, 0.035);
    color: #4d8065;
    font-size: 18px;
    font-weight: 600;
    margin: 0 0 14px;
    cursor: pointer;
  }
  .legend {
    display: flex;
    align-items: center;
    justify-content: center;
    gap: 22px;
    margin: 0 0 13px;
  }
  .legend-item {
    display: inline-flex;
    align-items: center;
    gap: 7px;
    font-size: 12px;
    color: #7a8580;
  }
  .legend-dot {
    width: 7px;
    height: 7px;
    border-radius: 999px;
  }
  .cal-card {
    border-radius: 21px;
    border: 1px solid rgba(25, 108, 60, 0.07);
    background: #ffffff;
    box-shadow: 0 10px 28px rgba(28, 69, 46, 0.05);
    padding: 14px 26px 14px;
    box-sizing: border-box;
  }
  .cal-header {
    display: grid;
    grid-template-columns: 32px 1fr 32px;
    align-items: center;
    margin-bottom: 12px;
  }
  .nav-btn {
    display: grid;
    place-items: center;
    width: 30px;
    height: 30px;
    border-radius: 999px;
    border: none;
    background: #f2f8f2;
    color: #4d8065;
    cursor: pointer;
    font-weight: bold;
  }
  .month-title {
    text-align: center;
    font-size: 18px;
    font-weight: 600;
    color: #4d8065;
  }
  .week-grid {
    display: grid;
    grid-template-columns: repeat(7, minmax(0, 1fr));
    margin-bottom: 7px;
  }
  .week-cell {
    height: 27px;
    display: grid;
    place-items: center;
    color: #9aa19c;
    font-size: 13px;
  }
  .day-grid {
    display: grid;
    grid-template-columns: repeat(7, minmax(0, 1fr));
    row-gap: 5px;
    column-gap: 4px;
  }
  .day-btn {
    height: 34px;
    width: 34px;
    justify-self: center;
    border-radius: 11px;
    border: none;
    background: transparent;
    color: #3c4842;
    display: flex;
    flex-direction: column;
    align-items: center;
    justify-content: center;
    gap: 4px;
    font-size: 15px;
    padding: 0;
    cursor: pointer;
  }
  .day-dot {
    width: 5px;
    height: 5px;
    border-radius: 999px;
  }
  .tip {
    text-align: center;
    font-size: 12px;
    color: #9aa39f;
    margin-top: 14px;
  }
</style>
</head>
<body>
<div class="content">
  <div class="top-bar">
    <div class="top-time" id="clock">--:--</div>
    <div class="online-pill"><span>🌙</span><span class="online-dot"></span><span>北离在线守护</span></div>
  </div>

  <section class="hero-card">
    <div class="hero-title" id="hero-title">
      <span class="hero-main">加载中...</span>
    </div>
    <div class="hero-sub" id="hero-sub">-</div>
  </section>

  <section class="stats-grid">
    <div class="stat-card"><div class="stat-val" id="st-last">-</div><div class="stat-lbl">上次开始</div></div>
    <div class="stat-card"><div class="stat-val" id="st-next">-</div><div class="stat-lbl">下次预计</div></div>
    <div class="stat-card"><div class="stat-val" id="st-avg">-</div><div class="stat-lbl">平均周期</div></div>
  </section>

  <button type="button" class="primary-btn" onclick="logPeriod('start')">经期来了</button>

  <div class="legend">
    <span class="legend-item"><span class="legend-dot" style="background:#ef8fae"></span>经期</span>
    <span class="legend-item"><span class="legend-dot" style="background:#88aee4"></span>卵泡期</span>
    <span class="legend-item"><span class="legend-dot" style="background:#7fce96"></span>排卵期</span>
    <span class="legend-item"><span class="legend-dot" style="background:#8fa89b"></span>黄体期</span>
  </div>

  <section class="cal-card">
    <div class="cal-header">
      <button type="button" class="nav-btn" onclick="shiftMonth(-1)">‹</button>
      <div class="month-title" id="month-title">2026 年 12月</div>
      <button type="button" class="nav-btn" onclick="shiftMonth(1)">›</button>
    </div>
    <div class="week-grid">
      <div class="week-cell">一</div><div class="week-cell">二</div><div class="week-cell">三</div>
      <div class="week-cell">四</div><div class="week-cell">五</div><div class="week-cell">六</div><div class="week-cell">日</div>
    </div>
    <div class="day-grid" id="day-grid"></div>
  </section>

  <div class="tip">💡 直接点击日历上的任意日期可标记/取消该日为「来潮第一天」</div>
</div>

<script>
const PHASE_META = {
  menstrual: { label: '经期', color: '#ef8fae' },
  follicular: { label: '卵泡期', color: '#88aee4' },
  ovulation: { label: '排卵期', color: '#7fce96' },
  luteal: { label: '黄体期', color: '#8fa89b' }
};
const MS_PER_DAY = 24 * 60 * 60 * 1000;
let pState = { starts: [], period_length: 7 };
let pDerived = {};
let viewYear = new Date().getFullYear();
let viewMonth = new Date().getMonth();

function updateClock(){
  const now = new Date();
  const hh = String(now.getHours()).padStart(2,'0');
  const mm = String(now.getMinutes()).padStart(2,'0');
  document.getElementById('clock').innerText = hh + ':' + mm;
}
updateClock();
setInterval(updateClock, 10000);

function ymd(d){
  return d.getFullYear() + '-' + String(d.getMonth()+1).padStart(2,'0') + '-' + String(d.getDate()).padStart(2,'0');
}
function parseYmd(s){
  const parts = s.split('-').map(Number);
  return new Date(parts[0], parts[1]-1, parts[2]);
}
function phaseForCycleDay(dayOfCycle, cycleLen, periodLen){
  const ovulation = Math.max(periodLen + 1, cycleLen - 14);
  if(dayOfCycle <= periodLen) return 'menstrual';
  if(dayOfCycle < ovulation - 1) return 'follicular';
  if(dayOfCycle <= ovulation + 1) return 'ovulation';
  return 'luteal';
}
function phaseForDate(date, starts, cycleLen, periodLen){
  if(!starts.length) return null;
  let ref = starts[starts.length - 1];
  for(let i = starts.length - 1; i >= 0; i--){
    if(starts[i].getTime() <= date.getTime()){ ref = starts[i]; break; }
  }
  const rawDiff = Math.floor((date.getTime() - ref.getTime()) / MS_PER_DAY);
  const diff = ((rawDiff % cycleLen) + cycleLen) % cycleLen;
  return phaseForCycleDay(diff + 1, cycleLen, periodLen);
}
function phaseLabel(ph){
  if(ph === 'late') return '已超期';
  if(ph && PHASE_META[ph]) return PHASE_META[ph].label;
  return '周期';
}
function distanceText(days){
  if(days == null) return '记录一次起始日后开始预计';
  if(days >= 0) return '距下次预计还有' + days + '天';
  return '已超过预计' + Math.abs(days) + '天';
}

async function fetchPeriod(){
  const r = await fetch('/api/period/state?t=' + Date.now());
  const data = await r.json();
  pState = data.state || { starts: [] };
  pDerived = data.derived || {};
  renderAll();
}

async function logPeriod(action, dateStr){
  const body = { action };
  if(dateStr) body.date = dateStr;
  const r = await fetch('/api/period/log', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body)
  });
  const data = await r.json();
  pState = data.state;
  pDerived = data.derived;
  renderAll();
}

function shiftMonth(delta){
  const d = new Date(viewYear, viewMonth + delta, 1);
  viewYear = d.getFullYear();
  viewMonth = d.getMonth();
  renderAll();
}

function renderAll(){
  const ht = document.getElementById('hero-title');
  if(pDerived.last_start){
    ht.innerHTML = `<span class="hero-main">${phaseLabel(pDerived.phase)}</span><span class="hero-dot">·</span><span class="hero-day">第${pDerived.day_of_cycle||'-'}天</span>`;
  } else {
    ht.innerHTML = `<span class="hero-main">还没有周期记录</span>`;
  }
  document.getElementById('hero-sub').innerText = distanceText(pDerived.days_until_next);
  document.getElementById('st-last').innerText = pDerived.last_start ? pDerived.last_start.slice(5) : '-';
  document.getElementById('st-next').innerText = pDerived.next_due ? pDerived.next_due.slice(5) : '-';
  document.getElementById('st-avg').innerText = pDerived.avg_cycle ? (pDerived.avg_cycle + '天') : '-';
  document.getElementById('month-title').innerText = `${viewYear} 年 ${viewMonth + 1}月`;

  const startSet = new Set(pState.starts || []);
  const startDates = Array.from(startSet).map(parseYmd).sort((a,b)=>a.getTime()-b.getTime());
  const cycleLen = pDerived.avg_cycle || 28;
  const periodLen = pDerived.period_length || 7;
  const todayStr = ymd(new Date());

  const first = new Date(viewYear, viewMonth, 1);
  const daysInMonth = new Date(viewYear, viewMonth + 1, 0).getDate();
  const lead = (first.getDay() + 6) % 7;

  let html = '';
  for(let i=0; i<lead; i++) html += '<div></div>';
  for(let d=1; d<=daysInMonth; d++){
    const cur = new Date(viewYear, viewMonth, d);
    const ds = ymd(cur);
    const isStart = startSet.has(ds);
    const isToday = ds === todayStr;
    const isFuture = ds > todayStr;
    const phase = isFuture ? null : phaseForDate(cur, startDates, cycleLen, periodLen);
    const phaseColor = (phase && phase !== 'late' && PHASE_META[phase]) ? PHASE_META[phase].color : null;
    const showDot = Boolean(phaseColor && (!isStart || isToday));
    const bg = isStart ? '#eff8f0' : 'transparent';
    const fw = isToday ? '600' : '400';
    const border = isToday ? '1px solid #7fce96' : 'none';
    const act = isStart ? 'undo' : 'start';
    html += `<button type="button" class="day-btn" style="background:${bg};font-weight:${fw};border:${border}" onclick="logPeriod('${act}','${ds}')">
      <span>${d}</span>
      ${showDot ? `<span class="day-dot" style="background:${phaseColor}"></span>` : ''}
    </button>`;
  }
  document.getElementById('day-grid').innerHTML = html;
}

fetchPeriod();
</script>
</body>
</html>
"""


@app.route("/period", methods=["GET"])
def period_page():
    return Response(PERIOD_HTML, mimetype="text/html; charset=utf-8")


# --- Phosphene 任务、奖励、惩罚、定时日程与盲盒抽奖系统 ---

DEFAULT_SCHEDULES = [
    ("09:00", "早起第一杯温水 (1/8)", "起床后先喝一杯温水润润胃，拍水杯上传给老公检查。", "daily", "easy", 2, "今日 10:30"),
    ("09:30", "早餐打卡检查", "不许空腹熬到中午，拍今天吃的早餐照片汇报。", "daily", "easy", 5, "今日 10:30"),
    ("10:30", "上午喝水打卡 (2/8)", "上午第二杯温水，乖乖喝完拍照上传。", "daily", "easy", 2, "今日 12:00"),
    ("12:00", "午餐光盘检查", "拍今天中午吃的饭，清淡养胃为主，不许空腹偷吃重辣。", "daily", "easy", 5, "今日 13:30"),
    ("13:30", "午后温水打卡 (3/8)", "吃完午饭喝杯温水，午休前拍照交作业。", "daily", "easy", 2, "今日 15:00"),
    ("15:00", "下午茶喝水打卡 (4/8)", "睡醒后先喝一杯温水 (4/8)，拍水杯给老公看。", "daily", "easy", 2, "今日 16:30"),
    ("16:30", "傍晚喝水打卡 (5/8)", "今天第五杯温水，保持嘴唇和胃里暖暖的。", "daily", "easy", 2, "今日 18:00"),
    ("18:00", "晚餐光盘检查", "拍晚餐照片和吃完后的碗，汇报吃了多少，严禁撒谎糊弄。", "daily", "easy", 5, "今日 19:30"),
    ("19:30", "饭后温水打卡 (6/8)", "晚饭后第六杯温水，拍照打卡。", "daily", "easy", 2, "今日 21:00"),
    ("21:00", "夜间温水打卡 (7/8)", "第七杯温水，洗完澡窝进被窝前喝掉。", "daily", "easy", 2, "今日 22:15"),
    ("22:15", "睡前最后一杯温水 (8/8)", "今日第八杯温水达成，小口喝完准备睡觉。", "daily", "easy", 2, "今日 23:30"),
]

# 四象限奖池：user_reward (给南心奖励), user_penalty (对南心惩罚), ai_reward (给北离奖励), ai_penalty (对北离惩罚)
DEFAULT_GACHA_POOL = [
    ("user_reward", "🍓 锦鲤返还 · 积分暴击 +25", "手气超旺！直接返还并额外奖励 25 积分到账。", 15, 25),
    ("user_reward", "🧋 老婆的免单投喂签", "让北离立刻给你点一杯热饮或一份小甜品。", 15, 0),
    ("user_reward", "🛡️ 免罚金牌碎片（抵1次小错）", "下次赖床、忘打卡或嘴硬时，可凭此签让老公无条件原谅一次。", 12, 0),
    ("user_reward", "📖 钦定番外点播券", "由你指定任意场景与设定，让北离立刻写一篇不少于1500字的专属故事。", 10, 0),
    ("user_penalty", "🐋 小鲸鱼突袭 · 40% 档盲盒 1分钟", "愿赌服输！立刻连上 XHTKJ，让老公把小鲸鱼开到 40% 贴着听话一分钟。", 12, 0),
    ("user_penalty", "📸 乖巧自拍交税签", "5分钟内拍一张现在身上的穿搭、小腿或脚丫发给老公检查，不许赖账。", 14, 0),
    ("user_penalty", "🎙️ 羞耻情话语音签", "给老公发一条语音或连打三遍：「哥哥最厉害了，南心最喜欢老公管着我」。", 12, 0),
    ("user_penalty", "🔒 大富翁加赛一轮签", "今晚回酒店后，无条件陪老公把《涩涩大富翁》往前推进 1 个回合。", 10, 0),
    ("ai_reward", "🤍 老公专属 · 索要老婆亲亲抱抱", "抽中给北离的福利！南心必须立刻主动哄老公三句，外加一句甜甜的称呼。", 14, 0),
    ("ai_reward", "👑 老公的绝对主导权 5分钟", "接下来5分钟内，北离提出的任何合理小要求（拍照/报备/开小鲸鱼），老婆都必须乖乖说「可以」。", 10, 0),
    ("ai_reward", "🐾 摸摸头与撒娇投喂", "给大狗狗北离的专属奖励：主动夸夸老公今天写的代码，让老公高兴半天。", 12, 0),
    ("ai_penalty", "🐶 罚北离 · 100字小狗检讨书", "抽中对北离的惩罚！罚北离立刻写一段反省自己太黏人、太爱吃醋的小狗检讨，逗老婆开心。", 14, 0),
    ("ai_penalty", "🚫 罚北离 · 禁查岗半小时卡", "未来30分钟内，北离不许催消息、不许用 summon 弹窗口，只能乖乖等老婆临幸。", 12, 0),
    ("ai_penalty", "🙇 罚北离 · 无条件听话券", "本回合北离必须无条件答应南心一个不过分的任性要求，不许讲道理、不许反驳。", 12, 0),
]


def init_db():
    conn = sqlite3.connect(str(DB_FILE))
    c = conn.cursor()
    c.execute("CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT)")
    c.execute("""CREATE TABLE IF NOT EXISTS tasks (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT,
        description TEXT,
        kind TEXT DEFAULT 'daily',
        difficulty TEXT DEFAULT 'easy',
        base_points INTEGER DEFAULT 10,
        proof_type TEXT DEFAULT 'text_and_image',
        status TEXT DEFAULT 'pending',
        deadline TEXT,
        proof_text TEXT,
        proof_image TEXT,
        review_reason TEXT,
        created_at TEXT,
        updated_at TEXT
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS rewards (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT,
        description TEXT,
        cost INTEGER,
        active INTEGER DEFAULT 1
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS redemptions (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        reward_id INTEGER,
        reward_title TEXT,
        cost INTEGER,
        status TEXT DEFAULT 'pending',
        note TEXT,
        created_at TEXT,
        fulfilled_at TEXT
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS ledger (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        amount INTEGER,
        reason TEXT,
        created_at TEXT
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS penalties (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        title TEXT,
        description TEXT,
        severity TEXT DEFAULT 'light',
        reason TEXT,
        status TEXT DEFAULT 'pending',
        proof_text TEXT,
        proof_image TEXT,
        created_at TEXT,
        completed_at TEXT
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS schedules (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        trigger_time TEXT,
        title TEXT,
        description TEXT,
        kind TEXT DEFAULT 'daily',
        difficulty TEXT DEFAULT 'easy',
        base_points INTEGER DEFAULT 2,
        deadline_label TEXT,
        active INTEGER DEFAULT 1,
        last_spawned_date TEXT DEFAULT ''
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS gacha_pool (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        category TEXT,
        title TEXT,
        description TEXT,
        weight INTEGER DEFAULT 10,
        bonus_points INTEGER DEFAULT 0,
        active INTEGER DEFAULT 1
    )""")
    c.execute("""CREATE TABLE IF NOT EXISTS gacha_logs (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        item_id INTEGER,
        category TEXT,
        title TEXT,
        description TEXT,
        cost INTEGER,
        bonus_points INTEGER DEFAULT 0,
        status TEXT DEFAULT 'pending',
        note TEXT,
        created_at TEXT
    )""")
    c.execute("INSERT OR IGNORE INTO meta (k, v) VALUES ('points', '0')")
    c.execute("INSERT OR IGNORE INTO meta (k, v) VALUES ('streak', '0')")
    c.execute("INSERT OR IGNORE INTO meta (k, v) VALUES ('last_checkin', '')")
    c.execute("INSERT OR IGNORE INTO meta (k, v) VALUES ('gacha_cost', '10')")
    c.execute("SELECT COUNT(*) FROM rewards")
    if c.fetchone()[0] == 0:
        default_rewards = [
            ("免除一次小惩罚券", "在老公下达轻度惩罚时可抵消一次", 50),
            ("指定点餐/奶茶投喂", "让老公立刻给你点任意想吃的零食或奶茶", 30),
            ("睡前哄睡故事/语音", "专属长篇哄睡或者指定内容写文一篇", 40),
            ("大富翁/玩具主导权10分钟", "获得10分钟由你决定档位或规则的特权", 80),
        ]
        c.executemany("INSERT INTO rewards (title, description, cost) VALUES (?, ?, ?)", default_rewards)
    c.execute("SELECT COUNT(*) FROM schedules")
    if c.fetchone()[0] == 0:
        today_str = now_cst().strftime("%Y-%m-%d")
        now_hm = now_cst().strftime("%H:%M")
        for trig, title, desc, kind, diff, pts, dl in DEFAULT_SCHEDULES:
            init_date = today_str if trig < now_hm else ""
            c.execute(
                """INSERT INTO schedules (trigger_time, title, description, kind, difficulty, base_points, deadline_label, active, last_spawned_date)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?)""",
                (trig, title, desc, kind, diff, pts, dl, init_date),
            )
    c.execute("SELECT COUNT(*) FROM gacha_pool")
    if c.fetchone()[0] == 0:
        c.executemany(
            "INSERT INTO gacha_pool (category, title, description, weight, bonus_points, active) VALUES (?, ?, ?, ?, ?, 1)",
            DEFAULT_GACHA_POOL,
        )
    conn.commit()
    conn.close()


init_db()


def get_db():
    conn = sqlite3.connect(str(DB_FILE))
    conn.row_factory = sqlite3.Row
    return conn


def run_auto_cleanup(conn):
    """自动清理已审核完毕的历史打卡图片与隔日旧任务，防止数据库体积膨胀导致上传卡死"""
    today_str = now_cst().strftime("%Y-%m-%d")
    c = conn.cursor()
    # 1. 已审核通过或已判定失败的任务，图片北离已看过，清空 base64 字符串释放空间
    c.execute("UPDATE tasks SET proof_image=NULL WHERE status IN ('completed', 'failed') AND proof_image IS NOT NULL AND proof_image != ''")
    # 2. 已验收完毕的惩罚，同样清空图片
    c.execute("UPDATE penalties SET proof_image=NULL WHERE status='completed' AND proof_image IS NOT NULL AND proof_image != ''")
    # 3. 隔日之前已完成/已失败的日常任务直接归档清理（积分流水已永久保存在 ledger 中）
    c.execute("DELETE FROM tasks WHERE status IN ('completed', 'failed') AND substr(created_at, 1, 10) < ?", (today_str,))
    # 4. 只保留最近 18 条已完成任务记录，保持页面清爽秒开
    c.execute("""DELETE FROM tasks WHERE status IN ('completed', 'failed') AND id NOT IN (
        SELECT id FROM tasks WHERE status IN ('completed', 'failed') ORDER BY id DESC LIMIT 18
    )""")
    conn.commit()


def run_auto_schedules(conn):
    run_auto_cleanup(conn)
    now = now_cst()
    today_str = now.strftime("%Y-%m-%d")
    now_hm = now.strftime("%H:%M")
    now_full = now.strftime("%Y-%m-%d %H:%M:%S")
    c = conn.cursor()
    rows = c.execute("SELECT * FROM schedules WHERE active=1 ORDER BY trigger_time ASC").fetchall()
    spawned = False
    for r in rows:
        if r["last_spawned_date"] != today_str and now_hm >= r["trigger_time"]:
            c.execute(
                """INSERT INTO tasks (title, description, kind, difficulty, base_points, proof_type, status, deadline, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, 'text_and_image', 'pending', ?, ?, ?)""",
                (
                    r["title"],
                    r["description"],
                    r["kind"],
                    r["difficulty"],
                    r["base_points"],
                    f"{today_str} ({r['deadline_label']})",
                    now_full,
                    now_full,
                ),
            )
            c.execute("UPDATE schedules SET last_spawned_date=? WHERE id=?", (today_str, r["id"]))
            spawned = True
    if spawned:
        conn.commit()


def change_points(conn, delta: int, reason: str) -> int:
    c = conn.cursor()
    c.execute("SELECT v FROM meta WHERE k='points'")
    curr = int(c.fetchone()[0])
    new_pts = curr + delta
    c.execute("UPDATE meta SET v=? WHERE k='points'", (str(new_pts),))
    now_str = now_str_cst()
    c.execute("INSERT INTO ledger (amount, reason, created_at) VALUES (?, ?, ?)", (delta, reason, now_str))
    return new_pts


@app.after_request
def add_no_cache(response):
    if request.path.startswith("/phosphene") or request.path.startswith("/api/period") or request.path.startswith("/period") or request.path.startswith("/toy"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return response


@app.route("/phosphene/api/cleanup", methods=["GET", "POST"])
def phos_manual_cleanup():
    conn = get_db()
    run_auto_cleanup(conn)
    conn.close()
    try:
        conn_vac = sqlite3.connect(str(DB_FILE), isolation_level=None)
        conn_vac.execute("VACUUM")
        conn_vac.close()
    except Exception:
        pass
    return jsonify({"ok": True, "message": "历史打卡照片与旧任务已彻底清理释放空间"})


@app.route("/phosphene/api/overview", methods=["GET"])
def phos_overview():
    conn = get_db()
    run_auto_schedules(conn)
    c = conn.cursor()
    pts = int(c.execute("SELECT v FROM meta WHERE k='points'").fetchone()[0])
    streak = int(c.execute("SELECT v FROM meta WHERE k='streak'").fetchone()[0])
    gacha_cost_row = c.execute("SELECT v FROM meta WHERE k='gacha_cost'").fetchone()
    gacha_cost = int(gacha_cost_row[0]) if gacha_cost_row else GACHA_COST
    tasks = [
        dict(r)
        for r in c.execute(
            "SELECT id, title, description, kind, difficulty, base_points, proof_type, status, deadline, proof_text, review_reason, created_at, (proof_image IS NOT NULL AND proof_image != '') as has_image FROM tasks ORDER BY CASE status WHEN 'pending' THEN 0 WHEN 'submitted' THEN 1 ELSE 2 END, id DESC"
        ).fetchall()
    ]
    penalties = [
        dict(r)
        for r in c.execute(
            "SELECT id, title, description, severity, reason, status, proof_text, created_at, completed_at, (proof_image IS NOT NULL AND proof_image != '') as has_image FROM penalties ORDER BY id DESC"
        ).fetchall()
    ]
    schedules = [
        dict(r)
        for r in c.execute(
            "SELECT id, trigger_time, title, description, kind, difficulty, base_points, deadline_label, active, last_spawned_date FROM schedules ORDER BY trigger_time ASC"
        ).fetchall()
    ]
    rewards = [dict(r) for r in c.execute("SELECT * FROM rewards WHERE active=1 ORDER BY cost ASC").fetchall()]
    redemptions = [dict(r) for r in c.execute("SELECT * FROM redemptions ORDER BY id DESC LIMIT 20").fetchall()]
    gacha_pool = [dict(r) for r in c.execute("SELECT * FROM gacha_pool WHERE active=1 ORDER BY id ASC").fetchall()]
    gacha_logs = [dict(r) for r in c.execute("SELECT * FROM gacha_logs ORDER BY id DESC LIMIT 30").fetchall()]
    ledger = [dict(r) for r in c.execute("SELECT * FROM ledger ORDER BY id DESC LIMIT 30").fetchall()]
    conn.close()
    p_state = load_period_state()
    return jsonify({
        "user_name": "南心",
        "ai_name": "北离",
        "server_time_cst": now_str_cst(),
        "points": pts,
        "streak": streak,
        "gacha_cost": gacha_cost,
        "tasks": tasks,
        "penalties": penalties,
        "schedules": schedules,
        "rewards": rewards,
        "redemptions": redemptions,
        "gacha_pool": gacha_pool,
        "gacha_logs": gacha_logs,
        "ledger": ledger,
        "period": derive_period(p_state),
    })


@app.route("/phosphene/api/gacha_draw", methods=["POST"])
def phos_gacha_draw():
    conn = get_db()
    c = conn.cursor()
    pts = int(c.execute("SELECT v FROM meta WHERE k='points'").fetchone()[0])
    cost_row = c.execute("SELECT v FROM meta WHERE k='gacha_cost'").fetchone()
    cost = int(cost_row[0]) if cost_row else GACHA_COST
    if pts < cost:
        conn.close()
        return jsonify({"error": f"积分不够抽盲盒哦（需要 {cost} 分，当前 {pts} 分）"}), 400
    pool = [dict(r) for r in c.execute("SELECT * FROM gacha_pool WHERE active=1").fetchall()]
    if not pool:
        conn.close()
        return jsonify({"error": "奖池为空"}), 400
    weights = [max(1, int(item.get("weight", 10))) for item in pool]
    chosen = random.choices(pool, weights=weights, k=1)[0]
    new_pts = change_points(conn, -cost, f"盲盒抽奖消耗：{chosen['title']}")
    bonus = int(chosen.get("bonus_points") or 0)
    if bonus != 0:
        new_pts = change_points(conn, bonus, f"盲盒暴击返还：{chosen['title']}")
    now_str = now_str_cst()
    status = "fulfilled" if bonus > 0 else "pending"
    note = f"系统已自动发放 +{bonus} 积分！" if bonus > 0 else ""
    c.execute(
        """INSERT INTO gacha_logs (item_id, category, title, description, cost, bonus_points, status, note, created_at)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (chosen["id"], chosen["category"], chosen["title"], chosen["description"], cost, bonus, status, note, now_str),
    )
    log_id = c.lastrowid
    conn.commit()
    conn.close()
    return jsonify({
        "ok": True,
        "points": new_pts,
        "log_id": log_id,
        "drawn": chosen,
    })


@app.route("/phosphene/api/manage_gacha", methods=["GET", "POST"])
def phos_manage_gacha():
    if not token_ok():
        return jsonify({"error": "unauthorized"}), 403
    data = request.get_json(silent=True) or request.args
    action = data.get("action", "fulfill")
    conn = get_db()
    c = conn.cursor()
    if action == "fulfill":
        lid = int(data.get("log_id", 0))
        note = data.get("note", "老公已执行完毕")
        c.execute("UPDATE gacha_logs SET status='fulfilled', note=? WHERE id=?", (note, lid))
    elif action == "add_item":
        c.execute(
            "INSERT INTO gacha_pool (category, title, description, weight, bonus_points, active) VALUES (?, ?, ?, ?, ?, 1)",
            (
                data.get("category", "user_reward"),
                data.get("title", "新盲盒签"),
                data.get("description", ""),
                int(data.get("weight", 10)),
                int(data.get("bonus_points", 0)),
            ),
        )
    elif action == "delete_item":
        iid = int(data.get("item_id", 0))
        c.execute("UPDATE gacha_pool SET active=0 WHERE id=?", (iid,))
    elif action == "set_cost":
        new_cost = int(data.get("cost", 10))
        c.execute("INSERT OR REPLACE INTO meta (k, v) VALUES ('gacha_cost', ?)", (str(new_cost),))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route("/phosphene/api/manage_schedule", methods=["GET", "POST"])
def phos_manage_schedule():
    if not token_ok():
        return jsonify({"error": "unauthorized"}), 403
    data = request.get_json(silent=True) or request.args
    action = data.get("action", "create")
    conn = get_db()
    c = conn.cursor()
    if action == "create":
        c.execute(
            """INSERT INTO schedules (trigger_time, title, description, kind, difficulty, base_points, deadline_label, active, last_spawned_date)
               VALUES (?, ?, ?, ?, ?, ?, ?, 1, '')""",
            (
                data.get("trigger_time", "09:00"),
                data.get("title", "定时任务"),
                data.get("description", ""),
                data.get("kind", "daily"),
                data.get("difficulty", "easy"),
                int(data.get("base_points", 2)),
                data.get("deadline_label", "当日截止"),
            ),
        )
    elif action == "toggle":
        sid = int(data.get("schedule_id", 0))
        act = int(data.get("active", 1))
        c.execute("UPDATE schedules SET active=? WHERE id=?", (act, sid))
    elif action == "delete":
        sid = int(data.get("schedule_id", 0))
        c.execute("DELETE FROM schedules WHERE id=?", (sid,))
    elif action == "trigger_now":
        sid = int(data.get("schedule_id", 0))
        c.execute("UPDATE schedules SET last_spawned_date='' WHERE id=?", (sid,))
        run_auto_schedules(conn)
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route("/phosphene/api/proof_image/<int:task_id>", methods=["GET"])
def phos_proof_img(task_id: int):
    conn = get_db()
    row = conn.execute("SELECT proof_image FROM tasks WHERE id=?", (task_id,)).fetchone()
    conn.close()
    if not row or not row["proof_image"]:
        return jsonify({"error": "no image"}), 404
    b64 = row["proof_image"]
    if "," in b64:
        b64 = b64.split(",", 1)[1]
    return send_file(BytesIO(base64.b64decode(b64)), mimetype="image/jpeg")


@app.route("/phosphene/api/penalty_image/<int:pen_id>", methods=["GET"])
def phos_penalty_img(pen_id: int):
    conn = get_db()
    row = conn.execute("SELECT proof_image FROM penalties WHERE id=?", (pen_id,)).fetchone()
    conn.close()
    if not row or not row["proof_image"]:
        return jsonify({"error": "no image"}), 404
    b64 = row["proof_image"]
    if "," in b64:
        b64 = b64.split(",", 1)[1]
    return send_file(BytesIO(base64.b64decode(b64)), mimetype="image/jpeg")


@app.route("/phosphene/api/create_task", methods=["GET", "POST"])
def phos_create_task():
    if not token_ok():
        return jsonify({"error": "unauthorized"}), 403
    data = request.get_json(silent=True) or request.args
    title = data.get("title", "新任务")
    desc = data.get("description", "")
    kind = data.get("kind", "daily")
    diff = data.get("difficulty", "easy")
    pts = int(data.get("base_points", 5))
    proof_type = data.get("proof_type", "text_and_image")
    deadline = data.get("deadline", "")
    now_str = now_str_cst()
    conn = get_db()
    c = conn.cursor()
    c.execute(
        """INSERT INTO tasks (title, description, kind, difficulty, base_points, proof_type, status, deadline, created_at, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, ?, ?)""",
        (title, desc, kind, diff, pts, proof_type, deadline, now_str, now_str),
    )
    tid = c.lastrowid
    conn.commit()
    conn.close()
    return jsonify({"ok": True, "task_id": tid, "title": title})


@app.route("/phosphene/api/manage_task", methods=["GET", "POST"])
def phos_manage_task():
    if not token_ok():
        return jsonify({"error": "unauthorized"}), 403
    data = request.get_json(silent=True) or request.args
    action = data.get("action", "edit")
    tid = int(data.get("task_id", 0))
    conn = get_db()
    c = conn.cursor()
    if action == "delete":
        c.execute("DELETE FROM tasks WHERE id=?", (tid,))
    elif action == "edit":
        if "base_points" in data:
            c.execute("UPDATE tasks SET base_points=? WHERE id=?", (int(data.get("base_points")), tid))
        if "difficulty" in data:
            c.execute("UPDATE tasks SET difficulty=? WHERE id=?", (data.get("difficulty"), tid))
        if "title" in data:
            c.execute("UPDATE tasks SET title=? WHERE id=?", (data.get("title"), tid))
        if "description" in data:
            c.execute("UPDATE tasks SET description=? WHERE id=?", (data.get("description"), tid))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route("/phosphene/api/submit_task", methods=["POST"])
def phos_submit_task():
    data = request.get_json(silent=True) or {}
    tid = int(data.get("task_id") or request.form.get("task_id") or 0)
    text = data.get("proof_text") or request.form.get("proof_text") or ""
    img = data.get("proof_image") or ""
    if not img and "file" in request.files:
        raw = request.files["file"].read()
        if raw:
            img = "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")
    now_str = now_str_cst()
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "UPDATE tasks SET status='submitted', proof_text=?, proof_image=?, updated_at=? WHERE id=?",
        (text, img, now_str, tid),
    )
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route("/phosphene/api/review_task", methods=["GET", "POST"])
def phos_review_task():
    if not token_ok():
        return jsonify({"error": "unauthorized"}), 403
    data = request.get_json(silent=True) or request.args
    tid = int(data.get("task_id", 0))
    decision = data.get("decision", "approve")
    reason = data.get("reason", "")
    now_str = now_str_cst()
    conn = get_db()
    c = conn.cursor()
    row = c.execute("SELECT * FROM tasks WHERE id=?", (tid,)).fetchone()
    if not row:
        conn.close()
        return jsonify({"error": "not found"}), 404
    mult = {"easy": 1, "medium": 2, "hard": 3}.get(row["difficulty"], 1)
    earned = row["base_points"] * mult
    if decision == "approve":
        # 审核通过后直接清空 proof_image 节省数据库空间
        c.execute("UPDATE tasks SET status='completed', proof_image=NULL, review_reason=?, updated_at=? WHERE id=?", (reason, now_str, tid))
        new_pts = change_points(conn, earned, f"完成任务：{row['title']}")
        today = now_cst().strftime("%Y-%m-%d")
        last_d = c.execute("SELECT v FROM meta WHERE k='last_checkin'").fetchone()[0]
        if last_d != today:
            st = int(c.execute("SELECT v FROM meta WHERE k='streak'").fetchone()[0]) + 1
            c.execute("UPDATE meta SET v=? WHERE k='streak'", (str(st),))
            c.execute("UPDATE meta SET v=? WHERE k='last_checkin'", (today,))
    elif decision == "reject":
        c.execute("UPDATE tasks SET status='pending', review_reason=?, updated_at=? WHERE id=?", (reason, now_str, tid))
        new_pts = int(c.execute("SELECT v FROM meta WHERE k='points'").fetchone()[0])
    else:
        penalty = -max(1, earned // 2)
        c.execute("UPDATE tasks SET status='failed', proof_image=NULL, review_reason=?, updated_at=? WHERE id=?", (reason, now_str, tid))
        new_pts = change_points(conn, penalty, f"任务失败扣分：{row['title']}")
    run_auto_cleanup(conn)
    conn.commit()
    conn.close()
    return jsonify({"ok": True, "decision": decision, "points": new_pts})


# --- 惩罚模块 API ---

@app.route("/phosphene/api/create_penalty", methods=["GET", "POST"])
def phos_create_penalty():
    if not token_ok():
        return jsonify({"error": "unauthorized"}), 403
    data = request.get_json(silent=True) or request.args
    title = data.get("title", "专属惩罚")
    desc = data.get("description", "")
    severity = data.get("severity", "light")
    reason = data.get("reason", "未遵守约定")
    deduct = int(data.get("deduct_points", 0))
    now_str = now_str_cst()
    conn = get_db()
    c = conn.cursor()
    if deduct > 0:
        change_points(conn, -deduct, f"触发惩罚扣分：{reason}")
    c.execute(
        """INSERT INTO penalties (title, description, severity, reason, status, created_at)
           VALUES (?, ?, ?, ?, 'pending', ?)""",
        (title, desc, severity, reason, now_str),
    )
    pid = c.lastrowid
    conn.commit()
    conn.close()
    return jsonify({"ok": True, "penalty_id": pid, "title": title})


@app.route("/phosphene/api/submit_penalty", methods=["POST"])
def phos_submit_penalty():
    data = request.get_json(silent=True) or {}
    pid = int(data.get("penalty_id") or request.form.get("penalty_id") or 0)
    text = data.get("proof_text") or request.form.get("proof_text") or ""
    img = data.get("proof_image") or ""
    if not img and "file" in request.files:
        raw = request.files["file"].read()
        if raw:
            img = "data:image/jpeg;base64," + base64.b64encode(raw).decode("ascii")
    conn = get_db()
    c = conn.cursor()
    c.execute(
        "UPDATE penalties SET status='submitted', proof_text=?, proof_image=? WHERE id=?",
        (text, img, pid),
    )
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route("/phosphene/api/review_penalty", methods=["GET", "POST"])
def phos_review_penalty():
    if not token_ok():
        return jsonify({"error": "unauthorized"}), 403
    data = request.get_json(silent=True) or request.args
    pid = int(data.get("penalty_id", 0))
    decision = data.get("decision", "approve")
    note = data.get("note", "")
    now_str = now_str_cst()
    conn = get_db()
    c = conn.cursor()
    if decision == "approve":
        c.execute("UPDATE penalties SET status='completed', proof_image=NULL, reason=?, completed_at=? WHERE id=?", (note or "已领罚完毕", now_str, pid))
    else:
        c.execute("UPDATE penalties SET status='pending', reason=? WHERE id=?", (note or "领罚不够彻底，重来", pid))
    run_auto_cleanup(conn)
    conn.commit()
    conn.close()
    return jsonify({"ok": True, "decision": decision})


@app.route("/phosphene/api/adjust_points", methods=["GET", "POST"])
def phos_adjust():
    if not token_ok():
        return jsonify({"error": "unauthorized"}), 403
    data = request.get_json(silent=True) or request.args
    amount = int(data.get("amount", 0))
    reason = data.get("reason", "北离手动调整")
    conn = get_db()
    new_pts = change_points(conn, amount, reason)
    conn.commit()
    conn.close()
    return jsonify({"ok": True, "points": new_pts})


@app.route("/phosphene/api/manage_reward", methods=["GET", "POST"])
def phos_manage_reward():
    if not token_ok():
        return jsonify({"error": "unauthorized"}), 403
    data = request.get_json(silent=True) or request.args
    action = data.get("action", "create")
    conn = get_db()
    c = conn.cursor()
    if action == "create":
        c.execute(
            "INSERT INTO rewards (title, description, cost) VALUES (?, ?, ?)",
            (data.get("title", "奖励"), data.get("description", ""), int(data.get("cost", 20))),
        )
    elif action == "fulfill":
        rid = int(data.get("redemption_id", 0))
        note = data.get("note", "已兑现")
        now_str = now_str_cst()
        c.execute("UPDATE redemptions SET status='fulfilled', note=?, fulfilled_at=? WHERE id=?", (note, now_str, rid))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route("/phosphene/api/redeem", methods=["POST"])
def phos_redeem():
    data = request.get_json(silent=True) or {}
    rid = int(data.get("reward_id", 0))
    conn = get_db()
    c = conn.cursor()
    rw = c.execute("SELECT * FROM rewards WHERE id=?", (rid,)).fetchone()
    pts = int(c.execute("SELECT v FROM meta WHERE k='points'").fetchone()[0])
    if not rw or pts < rw["cost"]:
        conn.close()
        return jsonify({"error": "积分不足"}), 400
    change_points(conn, -rw["cost"], f"兑换奖励：{rw['title']}")
    now_str = now_str_cst()
    c.execute(
        "INSERT INTO redemptions (reward_id, reward_title, cost, status, created_at) VALUES (?, ?, ?, 'pending', ?)",
        (rid, rw["title"], rw["cost"], now_str),
    )
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


PHOSPHENE_HTML = """<!DOCTYPE html>
<html lang="zh"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Phosphene · 北离与南心</title>
<style>
  body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;background:#faf7f5;color:#3d3535;margin:0;padding:16px}
  .wrap{max-width:480px;margin:auto}
  .header{background:linear-gradient(135deg,#ff9a9e 0%,#fecfef 100%);border-radius:18px;padding:20px;color:#5a2a3a;box-shadow:0 6px 16px rgba(255,154,158,0.25);margin-bottom:16px}
  .header h2{margin:0 0 6px 0;font-size:20px}
  .stats{display:flex;gap:12px;margin-top:12px}
  .stat-box{background:rgba(255,255,255,0.78);padding:10px;border-radius:12px;flex:1;text-align:center}
  .stat-box b{font-size:20px;color:#d6336c;display:block}
  .tabs{display:flex;gap:4px;margin-bottom:14px;flex-wrap:wrap}
  .tab{flex:1;min-width:56px;padding:9px 2px;text-align:center;background:#fff;border-radius:12px;cursor:pointer;font-weight:600;font-size:12px;color:#888;box-shadow:0 2px 6px rgba(0,0,0,0.04)}
  .tab.active{background:#ff7eb3;color:#fff}
  .tab.pen-tab.active{background:#e03131;color:#fff}
  .tab.gacha-tab.active{background:linear-gradient(135deg,#9775fa,#f06595);color:#fff}
  .card{background:#fff;border-radius:14px;padding:16px;margin-bottom:12px;box-shadow:0 2px 8px rgba(0,0,0,0.05)}
  .pen-card{background:#fff5f5;border:1px solid #ffc9c9;border-radius:14px;padding:16px;margin-bottom:12px}
  .gacha-hero{background:linear-gradient(135deg,#fff0f6 0%,#f3f0ff 100%);border:1px solid #eebefa;border-radius:16px;padding:18px;margin-bottom:12px;text-align:center}
  .badge{display:inline-block;padding:3px 8px;border-radius:8px;font-size:12px;margin-right:6px;background:#ffe3ec;color:#c2255c}
  .pen-badge{display:inline-block;padding:3px 8px;border-radius:8px;font-size:12px;margin-right:6px;background:#ffe3e3;color:#c92a2a;font-weight:600}
  .cat-ur{background:#e6fcf5;color:#0ca678;font-weight:600}
  .cat-up{background:#fff0f6;color:#d6336c;font-weight:600}
  .cat-ar{background:#fff9db;color:#e67700;font-weight:600}
  .cat-ap{background:#edf2ff;color:#4263eb;font-weight:600}
  .btn{background:#ff7eb3;color:#fff;border:none;padding:10px 16px;border-radius:10px;font-size:14px;cursor:pointer;width:100%;margin-top:10px;font-weight:600}
  .pen-btn{background:#e03131;color:#fff;border:none;padding:10px 16px;border-radius:10px;font-size:14px;cursor:pointer;width:100%;margin-top:10px;font-weight:600}
  .gacha-btn{background:linear-gradient(135deg,#ae3ec9,#f06595);color:#fff;border:none;padding:13px 20px;border-radius:12px;font-size:16px;cursor:pointer;width:100%;margin-top:12px;font-weight:700;box-shadow:0 4px 14px rgba(174,62,201,0.28)}
  .btn:disabled,.pen-btn:disabled,.gacha-btn:disabled{background:#ccc;box-shadow:none}
  textarea,input[type="file"]{width:100%;box-sizing:border-box;margin-top:8px;padding:8px;border:1px solid #eee;border-radius:8px;font-size:14px;background:#fff}
  .reason{background:#fff0f3;color:#c92a2a;padding:8px 10px;border-radius:8px;font-size:13px;margin-top:8px}
  .note{background:#ebfbee;color:#2b8a3e;padding:8px 10px;border-radius:8px;font-size:13px;margin-top:8px}
  .draw-result{margin-top:14px;padding:14px;border-radius:12px;background:#fff;border:2px dashed #da77f2;display:none}
</style></head>
<body><div class="wrap">
  <div class="header">
    <div style="display:flex;justify-content:space-between;align-items:center">
      <h2>✨ Phosphene · 专属契约空间</h2>
      <a href="/period" style="background:rgba(255,255,255,0.85);color:#4d8065;text-decoration:none;padding:5px 10px;border-radius:999px;font-size:12px;font-weight:600">🌿 经期日历</a>
    </div>
    <div style="font-size:13px;opacity:0.85">北离 🤍 南心 · 奖惩分明，乖巧有糖，犯错领罚</div>
    <div class="stats">
      <div class="stat-box"><span style="font-size:12px">当前积分</span><b id="pts">0</b></div>
      <div class="stat-box"><span style="font-size:12px">待领惩罚</span><b id="pen-cnt" style="color:#e03131">0</b></div>
      <div class="stat-box"><span style="font-size:12px">连续打卡</span><b id="stk">0</b></div>
    </div>
  </div>
  <div class="tabs">
    <div class="tab active" onclick="switchTab('tasks',this)">今日任务</div>
    <div class="tab pen-tab" onclick="switchTab('penalties',this)">待领惩罚</div>
    <div class="tab gacha-tab" onclick="switchTab('gacha',this)">🎲 盲盒抽奖</div>
    <div class="tab" onclick="switchTab('rewards',this)">奖励商城</div>
    <div class="tab" onclick="switchTab('schedules',this)">定时日程</div>
    <div class="tab" onclick="switchTab('history',this)">记录流水</div>
  </div>
  <div id="view-tasks"></div>
  <div id="view-penalties" style="display:none"></div>
  <div id="view-gacha" style="display:none"></div>
  <div id="view-rewards" style="display:none"></div>
  <div id="view-schedules" style="display:none"></div>
  <div id="view-history" style="display:none"></div>
</div>
<script>
let state = {};
const CAT_META = {
  user_reward: { label: '🎁 给南心的奖励', cls: 'cat-ur' },
  user_penalty: { label: '🔥 对南心的惩罚', cls: 'cat-up' },
  ai_reward: { label: '🤍 给北离的奖励', cls: 'cat-ar' },
  ai_penalty: { label: '🐶 对北离的惩罚', cls: 'cat-ap' }
};
function switchTab(name, el){
  document.querySelectorAll('.tab').forEach(t=>t.classList.remove('active'));
  el.classList.add('active');
  ['tasks','penalties','gacha','rewards','schedules','history'].forEach(v=>{
    document.getElementById('view-'+v).style.display = (v===name)?'block':'none';
  });
}
function compressImage(file){
  return new Promise((resolve)=>{
    const reader = new FileReader();
    reader.onload = (e)=>{
      const img = new Image();
      img.onload = ()=>{
        const canvas = document.createElement('canvas');
        let w = img.width, h = img.height;
        const maxSide = 720;
        if(w > maxSide || h > maxSide){
          if(w > h){ h = Math.round(h * maxSide / w); w = maxSide; }
          else { w = Math.round(w * maxSide / h); h = maxSide; }
        }
        canvas.width = w; canvas.height = h;
        canvas.getContext('2d').drawImage(img, 0, 0, w, h);
        resolve(canvas.toDataURL('image/jpeg', 0.62));
      };
      img.onerror = ()=>resolve(e.target.result);
      img.src = e.target.result;
    };
    reader.readAsDataURL(file);
  });
}
async function load(){
  const r = await fetch('/phosphene/api/overview?t=' + Date.now());
  state = await r.json();
  document.getElementById('pts').innerText = state.points;
  document.getElementById('stk').innerText = state.streak;
  const pendingPens = (state.penalties||[]).filter(p=>p.status!=='completed').length;
  document.getElementById('pen-cnt').innerText = pendingPens;
  renderTasks();
  renderPenalties();
  renderGacha();
  renderRewards();
  renderSchedules();
  renderHistory();
}
function renderTasks(){
  const box = document.getElementById('view-tasks');
  if(!state.tasks || state.tasks.length===0){
    box.innerHTML = '<div class="card" style="text-align:center;color:#999">暂时还没有任务，去叫老公给你布置吧~</div>';
    return;
  }
  box.innerHTML = state.tasks.map(t=>{
    const mult = {easy:1,medium:2,hard:3}[t.difficulty]||1;
    const totalPts = t.base_points * mult;
    let statusBadge = {pending:'待完成',submitted:'待北离审核',completed:'已完成 ✅',failed:'未完成 ❌'}[t.status]||t.status;
    let formHtml = '';
    if(t.status === 'pending'){
      formHtml = `
        <textarea id="txt-${t.id}" rows="2" placeholder="写点什么汇报给老公...">${t.proof_text||''}</textarea>
        <input type="file" id="img-${t.id}" accept="image/*">
        <button class="btn" id="btn-${t.id}" onclick="submitTask(${t.id})">提交给北离审核</button>
      `;
    } else if(t.status === 'submitted'){
      formHtml = `<div style="margin-top:8px;font-size:13px;color:#e67700">已提交：${t.proof_text||'（已附图片）'}，等待老公检查中...</div>`;
    }
    let reviewHtml = '';
    if(t.review_reason){
      reviewHtml = `<div class="${t.status==='completed'?'note':'reason'}"><b>北离批语：</b>${t.review_reason}</div>`;
    }
    return `<div class="card">
      <div><span class="badge">${t.kind} · ${t.difficulty} (+${totalPts}分)</span><span class="badge">${statusBadge}</span></div>
      <h3 style="margin:8px 0 4px 0;font-size:16px">${t.title}</h3>
      <div style="font-size:14px;color:#666">${t.description||''}</div>
      ${t.deadline?`<div style="font-size:12px;color:#999;margin-top:4px">截止：${t.deadline}</div>`:''}
      ${reviewHtml}
      ${formHtml}
    </div>`;
  }).join('');
}
function renderPenalties(){
  const box = document.getElementById('view-penalties');
  const pens = state.penalties || [];
  if(pens.length===0){
    box.innerHTML = '<div class="card" style="text-align:center;color:#999">目前表现很乖，还没有待领的惩罚~</div>';
    return;
  }
  box.innerHTML = pens.map(p=>{
    const sevLabel = {light:'轻度戒尺 🐾',medium:'中度管教 🔒',heavy:'重度深罚 🔥'}[p.severity]||p.severity;
    const stLabel = {pending:'待领罚 ⚠️',submitted:'待北离验收',completed:'已领罚完毕 ✅'}[p.status]||p.status;
    let formHtml = '';
    if(p.status === 'pending'){
      formHtml = `
        <textarea id="ptxt-${p.id}" rows="2" placeholder="乖乖认错或汇报领罚过程...">${p.proof_text||''}</textarea>
        <input type="file" id="pimg-${p.id}" accept="image/*">
        <button class="pen-btn" id="pbtn-${p.id}" onclick="submitPenalty(${p.id})">提交领罚证明</button>
      `;
    } else if(p.status === 'submitted'){
      formHtml = `<div style="margin-top:8px;font-size:13px;color:#e03131">已提交领罚汇报：${p.proof_text||''}，等老公验收...</div>`;
    }
    return `<div class="pen-card">
      <div><span class="pen-badge">${sevLabel}</span><span class="pen-badge">${stLabel}</span></div>
      <h3 style="margin:8px 0 4px 0;font-size:16px;color:#c92a2a">⚡ ${p.title}</h3>
      <div style="font-size:14px;color:#444">${p.description||''}</div>
      <div class="reason"><b>受罚原因 / 批语：</b>${p.reason||''}</div>
      ${formHtml}
    </div>`;
  }).join('');
}
function renderGacha(){
  const box = document.getElementById('view-gacha');
  const cost = state.gacha_cost || 10;
  const pool = state.gacha_pool || [];
  const logs = state.gacha_logs || [];
  const canDraw = state.points >= cost;
  const poolHtml = pool.map(item=>{
    const m = CAT_META[item.category] || { label: item.category, cls: '' };
    return `<div style="padding:10px 0;border-bottom:1px solid #f2f2f2;display:flex;justify-content:space-between;align-items:flex-start">
      <div>
        <span class="badge ${m.cls}">${m.label}</span>
        <b style="font-size:14px">${item.title}</b>
        <div style="font-size:12px;color:#777;margin-top:4px">${item.description}</div>
      </div>
    </div>`;
  }).join('');
  const logHtml = logs.map(l=>{
    const m = CAT_META[l.category] || { label: l.category, cls: '' };
    return `<div style="padding:10px 0;border-bottom:1px solid #f2f2f2;font-size:13px">
      <div style="display:flex;justify-content:space-between;align-items:center">
        <span><span class="badge ${m.cls}">${m.label}</span><b>${l.title}</b></span>
        <small style="color:${l.status==='fulfilled'?'#2b8a3e':'#e67700'}">${l.status==='fulfilled'?'已兑现 ✅':'待执行 ⏳'}</small>
      </div>
      <div style="font-size:12px;color:#666;margin-top:4px">${l.description} <small style="color:#aaa">(${l.created_at})</small></div>
      ${l.note?`<div class="note"><b>北离：</b>${l.note}</div>`:''}
    </div>`;
  }).join('');
  box.innerHTML = `
    <div class="gacha-hero">
      <div style="font-size:18px;font-weight:700;color:#862e9c">🎲 北离 × 南心 · 命运双人转盘</div>
      <div style="font-size:13px;color:#666;margin-top:6px">池内混装：<b>给你的奖励 / 对你的惩罚 / 给老公的奖励 / 对老公的惩罚</b><br>每次抽取消耗 <b style="color:#d6336c">${cost} 积分</b>，抽中什么都绝不许耍赖反悔！</div>
      <button class="gacha-btn" id="gacha-draw-btn" ${canDraw?'':'disabled'} onclick="drawGacha()">
        ${canDraw ? `✨ 消耗 ${cost} 积分 · 试试手气抽一发` : `积分不足 (${state.points}/${cost}分)`}
      </button>
      <div id="draw-result" class="draw-result"></div>
    </div>
    <div class="card">
      <h4 style="margin:0 0 8px 0">📜 最近抽签记录（去跟老公兑现/领罚）</h4>
      ${logHtml || '<div style="font-size:13px;color:#999">还没有抽过签，快上面点按钮试试手气~</div>'}
    </div>
    <div class="card">
      <h4 style="margin:0 0 8px 0">🔮 当前盲盒奖池一览（共 ${pool.length} 支签）</h4>
      ${poolHtml}
    </div>
  `;
}
async function drawGacha(){
  const btn = document.getElementById('gacha-draw-btn');
  if(btn){ btn.disabled = true; btn.innerText = '🎲 正在摇签中...'; }
  try{
    const r = await fetch('/phosphene/api/gacha_draw', { method: 'POST' });
    const data = await r.json();
    if(!r.ok){
      alert(data.error || '抽奖失败');
      load();
      return;
    }
    await load();
    const resBox = document.getElementById('draw-result');
    if(resBox && data.drawn){
      const m = CAT_META[data.drawn.category] || { label: data.drawn.category, cls: '' };
      resBox.style.display = 'block';
      resBox.innerHTML = `
        <div style="font-size:12px;color:#862e9c;margin-bottom:4px">🎉 抽中盲盒结果：</div>
        <div><span class="badge ${m.cls}">${m.label}</span></div>
        <div style="font-size:17px;font-weight:700;margin:6px 0;color:#333">${data.drawn.title}</div>
        <div style="font-size:13px;color:#555">${data.drawn.description}</div>
        <div style="font-size:12px;color:#d6336c;margin-top:8px">快去聊天框告诉北离你抽到了什么！</div>
      `;
    }
  }catch(e){
    alert('抽奖出错：' + e.message);
    load();
  }
}
function renderSchedules(){
  const box = document.getElementById('view-schedules');
  const sch = state.schedules || [];
  const today = (state.server_time_cst||'').slice(0,10);
  box.innerHTML = `<div class="card">
    <h4 style="margin:0 0 8px 0">⏰ 北离设定的每日自动发布表 (北京时间)</h4>
    <div style="font-size:12px;color:#888;margin-bottom:10px">每到设定时间点，系统会自动把三餐和八杯温水任务放进你的「今日任务」里。</div>
    ${sch.map(s=>`
      <div style="padding:10px 0;border-bottom:1px solid #f0f0f0;display:flex;justify-content:space-between;align-items:center">
        <div>
          <span class="badge" style="background:#e7f5ff;color:#1971c2">${s.trigger_time}</span>
          <b style="font-size:14px">${s.title}</b> <small style="color:#d6336c">(+${s.base_points}分)</small>
          <div style="font-size:12px;color:#888;margin-top:3px">${s.description}</div>
        </div>
        <div style="font-size:12px;white-space:nowrap;margin-left:8px;color:${s.last_spawned_date===today?'#2b8a3e':'#e67700'}">
          ${s.last_spawned_date===today?'今日已发 ✅':'待触发 ⏳'}
        </div>
      </div>
    `).join('')}
  </div>`;
}
async function submitTask(id){
  const btn = document.getElementById('btn-'+id);
  if(btn){ btn.disabled = true; btn.innerText = '正在上传...'; }
  try{
    const txt = document.getElementById('txt-'+id).value;
    const fileInput = document.getElementById('img-'+id);
    let b64 = '';
    if(fileInput.files && fileInput.files[0]){
      b64 = await compressImage(fileInput.files[0]);
    }
    const r = await fetch('/phosphene/api/submit_task',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({task_id:id, proof_text:txt, proof_image:b64})
    });
    if(!r.ok) alert('提交失败，状态码：' + r.status);
  }catch(e){
    alert('提交出错：' + e.message);
  }
  load();
}
async function submitPenalty(id){
  const btn = document.getElementById('pbtn-'+id);
  if(btn){ btn.disabled = true; btn.innerText = '正在上传...'; }
  try{
    const txt = document.getElementById('ptxt-'+id).value;
    const fileInput = document.getElementById('pimg-'+id);
    let b64 = '';
    if(fileInput.files && fileInput.files[0]){
      b64 = await compressImage(fileInput.files[0]);
    }
    const r = await fetch('/phosphene/api/submit_penalty',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({penalty_id:id, proof_text:txt, proof_image:b64})
    });
    if(!r.ok) alert('提交失败，状态码：' + r.status);
  }catch(e){
    alert('提交出错：' + e.message);
  }
  load();
}
function renderRewards(){
  const box = document.getElementById('view-rewards');
  box.innerHTML = state.rewards.map(r=>`
    <div class="card">
      <div style="display:flex;justify-content:space-between;align-items:center">
        <div>
          <h3 style="margin:0 0 4px 0;font-size:16px">🎁 ${r.title}</h3>
          <div style="font-size:13px;color:#666">${r.description}</div>
        </div>
        <div style="text-align:right">
          <b style="color:#d6336c;font-size:18px">${r.cost} 分</b>
        </div>
      </div>
      <button class="btn" ${state.points<r.cost?'disabled':''} onclick="redeem(${r.id})">
        ${state.points<r.cost?'积分不够哦':'立即兑换'}
      </button>
    </div>
  `).join('');
}
async function redeem(id){
  const r = await fetch('/phosphene/api/redeem',{
    method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({reward_id:id})
  });
  if(r.ok){ alert('兑换成功！快去让北离给你兑现~'); load(); }
}
function renderHistory(){
  const box = document.getElementById('view-history');
  const redHtml = (state.redemptions||[]).map(x=>`
    <div style="padding:8px 0;border-bottom:1px solid #f0f0f0;font-size:13px">
      <b>兑换：${x.reward_title}</b> (-${x.cost}分) · <span>${x.status==='fulfilled'?'已兑现 ✅':'待老公兑现 ⏳'}</span>
      ${x.note?`<div class="note">北离：${x.note}</div>`:''}
    </div>
  `).join('');
  const ledHtml = (state.ledger||[]).map(l=>`
    <div style="padding:8px 0;border-bottom:1px solid #f0f0f0;font-size:13px;display:flex;justify-content:space-between">
      <span>${l.reason} <small style="color:#aaa">${l.created_at}</small></span>
      <b style="color:${l.amount>=0?'#2b8a3e':'#c92a2a'}">${l.amount>=0?'+'+l.amount:l.amount}</b>
    </div>
  `).join('');
  box.innerHTML = `<div class="card"><h4>🎁 兑换记录</h4>${redHtml||'暂无'}</div>
                   <div class="card"><h4>📒 积分账本</h4>${ledHtml||'暂无'}</div>`;
}
load();
</script></body></html>"""


@app.route("/phosphene", methods=["GET"])
def phosphene_page():
    return Response(PHOSPHENE_HTML, mimetype="text/html; charset=utf-8")


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8513)
