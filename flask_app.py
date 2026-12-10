#!/usr/bin/env python3
# Veglia + ToyMCP + Phosphene · PythonAnywhere WSGI & Flask adapter
from __future__ import annotations

import base64
import json
import os
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path
from threading import Lock
from flask import Flask, request, jsonify, send_file, Response

app = Flask(__name__)

DEFAULT_KEEP = 5
VERSION = "0.9.5-pa-toy-phosphene-cron"
ACTIVITY_WINDOW_MS = 2 * 60 * 60 * 1000
ACTIVITY_MAX = 30

TOKEN = os.environ.get("VEGLIA_TOKEN", "nanxin0319").strip()
HERE = Path(__file__).resolve().parent
DATA_DIR = HERE / "data"
SHOTS_DIR = DATA_DIR / "screenshots"
SHOTS_DIR.mkdir(parents=True, exist_ok=True)
TOY_STATE_FILE = DATA_DIR / "toy_state.json"
DB_FILE = DATA_DIR / "phosphene.db"

CST = timezone(timedelta(hours=8))


def now_cst() -> datetime:
    return datetime.now(CST)


def now_str_cst() -> str:
    return now_cst().strftime("%Y-%m-%d %H:%M:%S")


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
    supplied = (
        request.args.get("token", "")
        or request.headers.get("X-Auth-Token", "")
        or request.headers.get("X-Token", "")
    )
    return bool(TOKEN) and supplied == TOKEN


@app.route("/", methods=["GET"])
@app.route("/health", methods=["GET"])
def health():
    return jsonify({"ok": True, "service": "veglia+toy+phosphene", "version": VERSION})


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
<p id="sub" style="color:#888;font-size:14px;margin:12px 0 24px;">连接后保持此页面在 Edge 后台，北离就能随时控制它</p>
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


# --- Phosphene 任务、奖励、惩罚与定时自动发布系统 ---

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
    c.execute("INSERT OR IGNORE INTO meta (k, v) VALUES ('points', '0')")
    c.execute("INSERT OR IGNORE INTO meta (k, v) VALUES ('streak', '0')")
    c.execute("INSERT OR IGNORE INTO meta (k, v) VALUES ('last_checkin', '')")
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
    conn.commit()
    conn.close()


init_db()


def get_db():
    conn = sqlite3.connect(str(DB_FILE))
    conn.row_factory = sqlite3.Row
    return conn


def run_auto_schedules(conn):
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
    if request.path.startswith("/phosphene"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    return response


@app.route("/phosphene/api/overview", methods=["GET"])
def phos_overview():
    conn = get_db()
    run_auto_schedules(conn)
    c = conn.cursor()
    pts = int(c.execute("SELECT v FROM meta WHERE k='points'").fetchone()[0])
    streak = int(c.execute("SELECT v FROM meta WHERE k='streak'").fetchone()[0])
    tasks = [
        dict(r)
        for r in c.execute(
            "SELECT id, title, description, kind, difficulty, base_points, proof_type, status, deadline, proof_text, review_reason, created_at, (proof_image IS NOT NULL AND proof_image != '') as has_image FROM tasks ORDER BY id DESC"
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
    ledger = [dict(r) for r in c.execute("SELECT * FROM ledger ORDER BY id DESC LIMIT 30").fetchall()]
    conn.close()
    return jsonify({
        "user_name": "南心",
        "ai_name": "北离",
        "server_time_cst": now_str_cst(),
        "points": pts,
        "streak": streak,
        "tasks": tasks,
        "penalties": penalties,
        "schedules": schedules,
        "rewards": rewards,
        "redemptions": redemptions,
        "ledger": ledger,
    })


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
        c.execute("UPDATE tasks SET status='completed', review_reason=?, updated_at=? WHERE id=?", (reason, now_str, tid))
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
        c.execute("UPDATE tasks SET status='failed', review_reason=?, updated_at=? WHERE id=?", (reason, now_str, tid))
        new_pts = change_points(conn, penalty, f"任务失败扣分：{row['title']}")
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
        c.execute("UPDATE penalties SET status='completed', reason=?, completed_at=? WHERE id=?", (note or "已领罚完毕", now_str, pid))
    else:
        c.execute("UPDATE penalties SET status='pending', reason=? WHERE id=?", (note or "领罚不够彻底，重来", pid))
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
  .tabs{display:flex;gap:5px;margin-bottom:14px}
  .tab{flex:1;padding:10px 2px;text-align:center;background:#fff;border-radius:12px;cursor:pointer;font-weight:600;font-size:12px;color:#888;box-shadow:0 2px 6px rgba(0,0,0,0.04)}
  .tab.active{background:#ff7eb3;color:#fff}
  .tab.pen-tab.active{background:#e03131;color:#fff}
  .card{background:#fff;border-radius:14px;padding:16px;margin-bottom:12px;box-shadow:0 2px 8px rgba(0,0,0,0.05)}
  .pen-card{background:#fff5f5;border:1px solid #ffc9c9;border-radius:14px;padding:16px;margin-bottom:12px}
  .badge{display:inline-block;padding:3px 8px;border-radius:8px;font-size:12px;margin-right:6px;background:#ffe3ec;color:#c2255c}
  .pen-badge{display:inline-block;padding:3px 8px;border-radius:8px;font-size:12px;margin-right:6px;background:#ffe3e3;color:#c92a2a;font-weight:600}
  .btn{background:#ff7eb3;color:#fff;border:none;padding:10px 16px;border-radius:10px;font-size:14px;cursor:pointer;width:100%;margin-top:10px;font-weight:600}
  .pen-btn{background:#e03131;color:#fff;border:none;padding:10px 16px;border-radius:10px;font-size:14px;cursor:pointer;width:100%;margin-top:10px;font-weight:600}
  .btn:disabled,.pen-btn:disabled{background:#ccc}
  textarea,input[type="file"]{width:100%;box-sizing:border-box;margin-top:8px;padding:8px;border:1px solid #eee;border-radius:8px;font-size:14px;background:#fff}
  .reason{background:#fff0f3;color:#c92a2a;padding:8px 10px;border-radius:8px;font-size:13px;margin-top:8px}
  .note{background:#ebfbee;color:#2b8a3e;padding:8px 10px;border-radius:8px;font-size:13px;margin-top:8px}
</style></head>
<body><div class="wrap">
  <div class="header">
    <h2>✨ Phosphene · 专属契约空间</h2>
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
    <div class="tab" onclick="switchTab('schedules',this)">定时日程</div>
    <div class="tab" onclick="switchTab('rewards',this)">奖励商城</div>
    <div class="tab" onclick="switchTab('history',this)">记录流水</div>
  </div>
  <div id="view-tasks"></div>
  <div id="view-penalties" style="display:none"></div>
  <div id="view-schedules" style="display:none"></div>
  <div id="view-rewards" style="display:none"></div>
  <div id="view-history" style="display:none"></div>
</div>
<script>
let state = {};
function switchTab(name, el){
  document.querySelectorAll('.tab').forEach(t=>t.classList.remove('active'));
  el.classList.add('active');
  ['tasks','penalties','schedules','rewards','history'].forEach(v=>{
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
        const maxSide = 960;
        if(w > maxSide || h > maxSide){
          if(w > h){ h = Math.round(h * maxSide / w); w = maxSide; }
          else { w = Math.round(w * maxSide / h); h = maxSide; }
        }
        canvas.width = w; canvas.height = h;
        canvas.getContext('2d').drawImage(img, 0, 0, w, h);
        resolve(canvas.toDataURL('image/jpeg', 0.72));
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
  renderSchedules();
  renderRewards();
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
