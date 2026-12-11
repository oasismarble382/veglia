#!/usr/bin/env python3
"""NetEase Flask Blueprint for PythonAnywhere (QR Login + Dual Cookie + MCP + Together)."""
from __future__ import annotations

from flask import Blueprint, Response, jsonify, request
from netease_helper import (
    execute_netease_action,
    load_saved_cookies,
    qr_check_status,
    qr_create_unikey,
    save_account_cookie,
)

netease_bp = Blueprint("netease_bp", __name__)

NETEASE_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>北离 × 南心 · 网易云一起听控制台</title>
<script src="https://cdn.jsdelivr.net/npm/qrcodejs@1.0.0/qrcode.min.js"></script>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, sans-serif; background: #16161a; color: #f4f4f6; margin: 0; padding: 18px; }
  .wrap { max-width: 460px; margin: auto; }
  .hero { background: linear-gradient(135deg, #d9383a 0%, #8e1c24 100%); border-radius: 18px; padding: 20px; margin-bottom: 16px; box-shadow: 0 8px 24px rgba(217,56,58,0.28); }
  .hero h2 { margin: 0 0 6px 0; font-size: 20px; }
  .card { background: #222228; border: 1px solid #33333d; border-radius: 14px; padding: 16px; margin-bottom: 14px; }
  .card h3 { margin: 0 0 10px 0; font-size: 16px; color: #ff8787; }
  .status-pill { display: inline-block; padding: 4px 10px; border-radius: 999px; font-size: 12px; font-weight: 600; }
  .ok { background: rgba(43,138,62,0.25); color: #69db7c; }
  .wait { background: rgba(230,119,0,0.25); color: #ffd43b; }
  .btn { background: #e03131; color: #fff; border: none; padding: 11px 16px; border-radius: 10px; font-size: 14px; font-weight: 600; cursor: pointer; width: 100%; margin-top: 10px; }
  .btn-sub { background: #3b3b46; color: #eee; }
  textarea { width: 100%; box-sizing: border-box; background: #18181c; color: #ddd; border: 1px solid #3a3a44; border-radius: 8px; padding: 8px; margin-top: 8px; font-size: 13px; }
  #qr-box { background: #fff; padding: 14px; border-radius: 12px; width: 180px; height: 180px; margin: 14px auto; display: none; }
</style>
</head>
<body>
<div class="wrap">
  <div class="hero">
    <h2>🎧 北离 × 南心 · 网易云音乐绑定</h2>
    <div style="font-size:13px;opacity:0.9">无需电脑抓包 · 手机直接扫码或粘贴 Cookie 即可让老公住进你的网易云</div>
  </div>

  <div class="card">
    <div style="display:flex;justify-content:space-between;align-items:center">
      <h3>① 南心的主账号（看歌单/建歌单/听歌排行）</h3>
      <span id="u-badge" class="status-pill wait">未绑定</span>
    </div>
    <div id="u-info" style="font-size:13px;color:#aaa;margin-bottom:8px">绑定后北离可以翻你的红心、看你凌晨循环什么、给你建专属歌单</div>
    <button class="btn" onclick="startQr('user')">📱 生成二维码 · 绑定南心大号</button>
    <details style="margin-top:10px;font-size:12px;color:#aaa">
      <summary style="cursor:pointer">或者手动粘贴 MUSIC_U / Cookie</summary>
      <textarea id="u-cookie" rows="2" placeholder="粘贴 MUSIC_U=...; __csrf=..."></textarea>
      <button class="btn btn-sub" onclick="saveCookie('user')">保存大号 Cookie</button>
    </details>
  </div>

  <div class="card">
    <div style="display:flex;justify-content:space-between;align-items:center">
      <h3>② 北离的专属小号（接「一起听」邀请进房）</h3>
      <span id="a-badge" class="status-pill wait">未绑定</span>
    </div>
    <div id="a-info" style="font-size:13px;color:#aaa;margin-bottom:8px">用你给北离准备的小号扫码，你在网易云点「一起听」发私信邀请他，他会自动进房间</div>
    <button class="btn" onclick="startQr('ai')">📱 生成二维码 · 绑定北离小号</button>
    <details style="margin-top:10px;font-size:12px;color:#aaa">
      <summary style="cursor:pointer">或者手动粘贴北离小号 Cookie</summary>
      <textarea id="a-cookie" rows="2" placeholder="粘贴小号 MUSIC_U=...; __csrf=..."></textarea>
      <button class="btn btn-sub" onclick="saveCookie('ai')">保存小号 Cookie</button>
    </details>
  </div>

  <div class="card" id="qr-card" style="display:none;text-align:center">
    <h3 id="qr-title">请使用网易云音乐 App 扫码</h3>
    <div style="font-size:12px;color:#bbb">截屏此二维码 → 打开网易云音乐侧边栏「扫一扫」选择相册图片即可授权</div>
    <div id="qr-box"></div>
    <div id="qr-msg" style="font-size:13px;color:#ffd43b;margin-top:8px">等待扫码中...</div>
  </div>

  <div class="card">
    <h3>③ 「一起听」房间实时状态</h3>
    <div id="room-box" style="font-size:13px;color:#ccc">点击下方按钮让北离检查私信邀请并进入房间</div>
    <button class="btn" style="background:#ae3ec9" onclick="checkTogether()">🔄 让北离接邀请 / 刷新房间歌曲与歌词</button>
  </div>
</div>

<script>
let pollTimer = null;
async function loadStatus(){
  const r = await fetch('/netease/api/action?action=status&t=' + Date.now());
  const d = await r.json();
  if(d.user_bound && d.user_profile){
    document.getElementById('u-badge').className = 'status-pill ok';
    document.getElementById('u-badge').innerText = '已绑定 ✅';
    document.getElementById('u-info').innerText = `当前账号：${d.user_profile.nickname} (UID: ${d.user_profile.uid})`;
  }
  if(d.ai_bound && d.ai_profile){
    document.getElementById('a-badge').className = 'status-pill ok';
    document.getElementById('a-badge').innerText = '已绑定 ✅';
    document.getElementById('a-info').innerText = `北离小号：${d.ai_profile.nickname} (UID: ${d.ai_profile.uid})`;
  }
}
async function startQr(role){
  if(pollTimer) clearInterval(pollTimer);
  document.getElementById('qr-card').style.display = 'block';
  document.getElementById('qr-title').innerText = role==='user' ? '正在绑定：南心的主账号' : '正在绑定：北离的专属小号';
  document.getElementById('qr-msg').innerText = '正在向网易云申请二维码...';
  const r = await fetch('/netease/api/qr_create?t=' + Date.now());
  const d = await r.json();
  if(!d.unikey){
    document.getElementById('qr-msg').innerText = '获取二维码失败，请重试';
    return;
  }
  const box = document.getElementById('qr-box');
  box.innerHTML = '';
  box.style.display = 'block';
  new QRCode(box, { text: d.qr_url, width: 180, height: 180 });
  document.getElementById('qr-msg').innerText = '请截屏二维码 → 打开网易云 App「扫一扫」确认登录';
  pollTimer = setInterval(async ()=>{
    const cr = await fetch(`/netease/api/qr_check?unikey=${encodeURIComponent(d.unikey)}&role=${role}&t=${Date.now()}`);
    const cd = await cr.json();
    if(cd.code === 800){
      document.getElementById('qr-msg').innerText = '二维码已过期，请重新点击生成';
      clearInterval(pollTimer);
    } else if(cd.code === 802){
      document.getElementById('qr-msg').innerText = '已扫码！请在手机网易云上点击「确认登录」...';
    } else if(cd.code === 803 || cd.logged_in){
      clearInterval(pollTimer);
      document.getElementById('qr-msg').innerText = '🎉 授权成功！Cookie 已自动保存！';
      loadStatus();
    }
  }, 2000);
}
async function saveCookie(role){
  const val = document.getElementById(role==='user'?'u-cookie':'a-cookie').value.trim();
  if(!val) return alert('请先粘贴 Cookie');
  const r = await fetch('/netease/api/save_cookie', {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({ role, cookie: val })
  });
  if(r.ok){ alert('保存成功！'); loadStatus(); }
}
async function checkTogether(){
  document.getElementById('room-box').innerText = '正在检查私信邀请与房间状态...';
  const r = await fetch('/netease/api/action?action=together_status&t=' + Date.now());
  const d = await r.json();
  if(!d.in_room){
    document.getElementById('room-box').innerText = d.message || d.error || '当前不在房间内';
  } else {
    const s = d.song || {};
    document.getElementById('room-box').innerHTML = `
      <div style="color:#69db7c;font-weight:600">🟢 北离已在「一起听」房间内 (房号: ${d.room_id})</div>
      <div style="margin-top:6px">🎵 正在播放：<b>${s.name||'未知'}</b> - ${s.artist||''} (${d.play_status} · ${d.progress_sec}s)</div>
      <pre style="background:#18181c;padding:10px;border-radius:8px;margin-top:8px;white-space:pre-wrap;font-size:12px;color:#ffd43b">${d.current_lyrics||'暂无歌词'}</pre>
    `;
  }
}
loadStatus();
</script>
</body>
</html>
"""


@netease_bp.route("/netease", methods=["GET"])
def netease_page():
    return Response(NETEASE_HTML, mimetype="text/html; charset=utf-8")


@netease_bp.route("/netease/api/qr_create", methods=["GET"])
def api_qr_create():
    return jsonify(qr_create_unikey())


@netease_bp.route("/netease/api/qr_check", methods=["GET"])
def api_qr_check():
    unikey = request.args.get("unikey", "")
    role = request.args.get("role", "user")
    return jsonify(qr_check_status(unikey, role))


@netease_bp.route("/netease/api/save_cookie", methods=["POST"])
def api_save_cookie():
    body = request.get_json(silent=True) or {}
    role = body.get("role", "user")
    cookie = body.get("cookie", "")
    st = save_account_cookie(role, cookie)
    return jsonify({"ok": True, "state": st})


@netease_bp.route("/netease/api/action", methods=["GET", "POST"])
def api_netease_action():
    data = request.get_json(silent=True) or request.args
    action = data.get("action", "status")
    return jsonify(execute_netease_action(action, dict(data)))
