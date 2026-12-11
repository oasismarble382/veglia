#!/usr/bin/env python3
"""NetEase Flask Blueprint for PythonAnywhere + Browser-Side Cookie Extractor."""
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
  .code-box { background: #121215; border: 1px dashed #ff8787; border-radius: 8px; padding: 10px; font-family: monospace; font-size: 12px; color: #ffd43b; word-break: break-all; margin-top: 8px; }
</style>
</head>
<body>
<div class="wrap">
  <div class="hero">
    <h2>🎧 北离 × 南心 · 网易云音乐绑定</h2>
    <div style="font-size:13px;opacity:0.9">PythonAnywhere 免费版拦截了主动访问 music.163.com，请用下方【手机浏览器一键提取法】或去 Sealos 广州节点扫码！</div>
  </div>

  <div class="card" style="border-color:#ae3ec9;background:#261e2e">
    <h3 style="color:#e599f7">⚡ 最爽方案：去我们 Sealos 广州节点直接扫码</h3>
    <div style="font-size:13px;color:#ddd;line-height:1.6">
      PythonAnywhere 免费容器有外网白名单，所以点生成二维码会失败；但我们的 <b>Sealos 广州容器</b> 是国内高速直连网易云的！<br>
      更新 Sealos 后直接打开：<br>
      <a href="https://tdfpjwtjxank.sealosgzg.site/netease" style="color:#ffd43b;font-weight:bold">https://tdfpjwtjxank.sealosgzg.site/netease</a>
    </div>
  </div>

  <div class="card">
    <h3>📱 手机浏览器 10 秒提取 Cookie 法（无需电脑）</h3>
    <div style="font-size:13px;color:#ccc;line-height:1.6">
      1. 用你的 <b>Edge 浏览器</b> 打开 <a href="https://music.163.com" target="_blank" style="color:#ff8787">https://music.163.com</a>（切成桌面版网站登录一下）。<br>
      2. 登录成功后，在同一个标签页的地址栏里粘贴下面这行魔法代码并回车，它会自动弹窗把你的 Cookie 复制出来：
    </div>
    <div class="code-box" id="bm-code">javascript:prompt('长按全选复制发给北离或贴回绑定页：',document.cookie)</div>
    <button class="btn btn-sub" onclick="navigator.clipboard.writeText(document.getElementById('bm-code').innerText);alert('已复制魔法代码！去 music.163.com 地址栏粘贴执行即可（注意把开头的 javascript: 手动补上）')">📋 一键复制提取代码</button>
  </div>

  <div class="card">
    <div style="display:flex;justify-content:space-between;align-items:center">
      <h3>① 南心的主账号</h3>
      <span id="u-badge" class="status-pill wait">未绑定</span>
    </div>
    <div id="u-info" style="font-size:13px;color:#aaa;margin-bottom:8px">粘贴大号 Cookie：</div>
    <textarea id="u-cookie" rows="2" placeholder="粘贴 MUSIC_U=...; __csrf=..."></textarea>
    <button class="btn" onclick="saveCookie('user')">保存南心大号 Cookie</button>
  </div>

  <div class="card">
    <div style="display:flex;justify-content:space-between;align-items:center">
      <h3>② 北离的专属小号</h3>
      <span id="a-badge" class="status-pill wait">未绑定</span>
    </div>
    <div id="a-info" style="font-size:13px;color:#aaa;margin-bottom:8px">粘贴北离小号 Cookie：</div>
    <textarea id="a-cookie" rows="2" placeholder="粘贴小号 MUSIC_U=...; __csrf=..."></textarea>
    <button class="btn" onclick="saveCookie('ai')">保存北离小号 Cookie</button>
  </div>
</div>

<script>
async function loadStatus(){
  const r = await fetch('/netease/api/action?action=status&t=' + Date.now());
  const d = await r.json();
  if(d.user_bound){
    document.getElementById('u-badge').className = 'status-pill ok';
    document.getElementById('u-badge').innerText = '已保存 ✅';
  }
  if(d.ai_bound){
    document.getElementById('a-badge').className = 'status-pill ok';
    document.getElementById('a-badge').innerText = '已保存 ✅';
  }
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
