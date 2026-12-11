#!/usr/bin/env python3
"""NetEase Cloud Music QR Login + Dual Cookie Manager + MCP Server Proxy for PythonAnywhere / Sealos."""
from __future__ import annotations

import base64
import hashlib
import http.cookiejar
import json
import os
import secrets
import string
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA_DIR = HERE / "data"
DATA_DIR.mkdir(parents=True, exist_ok=True)
NETEASE_STATE_FILE = DATA_DIR / "netease_cookies.json"

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

_WEAPI_PRESET_KEY = b"0CoJUm6Qyw8W8jud"
_WEAPI_IV = b"0102030405060708"
_WEAPI_PUB_E = 0x010001
_WEAPI_MODULUS = int(
    "00e0b509f6259df8642dbc35662901477df22677ec152b5ff68ace615bb7b725152b3ab17a876aea8a5aa76d2e417629ec"
    "4ee341f56135fccf695280104e0312ecbda92557c93870114af6c9d05c4f7f0c3685b7a46bee255932575cce10b424d8"
    "13cfe4875d3e82047b97ddef52741d546b8e289dc6935b3ece0462db0a22b8e7",
    16,
)


def _rotl8(x, s):
    return ((x << s) | (x >> (8 - s))) & 0xFF


def _xtime(a):
    return ((a << 1) ^ 0x1B) & 0xFF if a & 0x80 else a << 1


def _build_sbox():
    sbox = [0] * 256
    p = q = 1
    while True:
        p = p ^ ((p << 1) & 0xFF) ^ (0x1B if p & 0x80 else 0)
        q ^= q << 1
        q ^= q << 2
        q ^= q << 4
        q &= 0xFF
        if q & 0x80:
            q ^= 0x09
        x = q ^ _rotl8(q, 1) ^ _rotl8(q, 2) ^ _rotl8(q, 3) ^ _rotl8(q, 4)
        sbox[p] = x ^ 0x63
        if p == 1:
            break
    sbox[0] = 0x63
    return sbox


_SBOX = _build_sbox()


def _expand_key(key):
    w = [list(key[i : i + 4]) for i in range(0, 16, 4)]
    rcon = 1
    for i in range(4, 44):
        t = list(w[i - 1])
        if i % 4 == 0:
            t = t[1:] + t[:1]
            t = [_SBOX[b] for b in t]
            t[0] ^= rcon
            rcon = _xtime(rcon)
        w.append([w[i - 4][j] ^ t[j] for j in range(4)])
    return [sum(w[r * 4 : r * 4 + 4], []) for r in range(11)]


def _encrypt_block(block, rks):
    s = [b ^ k for b, k in zip(block, rks[0])]
    for r in range(1, 11):
        s = [_SBOX[b] for b in s]
        s = [s[((i // 4 + i % 4) % 4) * 4 + i % 4] for i in range(16)]
        if r != 10:
            m = []
            for c in range(4):
                a = s[c * 4 : c * 4 + 4]
                t = a[0] ^ a[1] ^ a[2] ^ a[3]
                m += [a[i] ^ t ^ _xtime(a[i] ^ a[(i + 1) % 4]) for i in range(4)]
            s = m
        s = [b ^ k for b, k in zip(s, rks[r])]
    return s


def _aes_cbc_encrypt(data, key, iv):
    pad = 16 - len(data) % 16
    data = data + bytes([pad]) * pad
    rks = _expand_key(key)
    prev = list(iv)
    out = bytearray()
    for i in range(0, len(data), 16):
        prev = _encrypt_block([b ^ p for b, p in zip(data[i : i + 16], prev)], rks)
        out += bytes(prev)
    return bytes(out)


def weapi_encrypt(payload):
    text = json.dumps(payload).encode()
    alphabet = string.ascii_letters + string.digits
    secret = "".join(secrets.choice(alphabet) for _ in range(16)).encode()
    first = base64.b64encode(_aes_cbc_encrypt(text, _WEAPI_PRESET_KEY, _WEAPI_IV))
    params = base64.b64encode(_aes_cbc_encrypt(first, secret, _WEAPI_IV)).decode()
    rs = pow(int(secret[::-1].hex(), 16), _WEAPI_PUB_E, _WEAPI_MODULUS)
    return {"params": params, "encSecKey": format(rs, "x").zfill(256)}


def _base_device_cookie() -> str:
    nuid = secrets.token_hex(16)
    now_ms = int(time.time() * 1000)
    return (
        f"os=pc; appver=3.1.17.204416; __remember_me=true; "
        f"_ntes_nuid={nuid}; _ntes_nnid={nuid},{now_ms}; NMTID=00O{secrets.token_hex(16)}"
    )


def weapi_post_with_cookies(path: str, payload: dict, cookie_str: str = "") -> tuple[dict, str]:
    """Call NetEase weapi and return (response_json, merged_set_cookie_string)."""
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    base_cookie = cookie_str.strip() or _base_device_cookie()
    url = f"https://music.163.com/weapi{path}"
    body = urllib.parse.urlencode(weapi_encrypt(payload)).encode()
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Cookie": base_cookie,
            "Content-Type": "application/x-www-form-urlencoded",
            "User-Agent": _UA,
            "Referer": "https://music.163.com/",
            "Origin": "https://music.163.com",
        },
        method="POST",
    )
    try:
        with opener.open(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8", "replace")
            data = json.loads(raw)
            jar_dict = {}
            for part in base_cookie.split(";"):
                k, sep, v = part.strip().partition("=")
                if sep and k:
                    jar_dict[k.strip()] = v.strip()
            for c in cj:
                if c.name and c.value:
                    jar_dict[c.name] = c.value
            for hdr in resp.headers.get_all("Set-Cookie") or []:
                first_pair = hdr.split(";", 1)[0]
                k, sep, v = first_pair.strip().partition("=")
                if sep and k and v:
                    jar_dict[k.strip()] = v.strip()
            merged_cookie = "; ".join(f"{k}={v}" for k, v in jar_dict.items())
            return data, merged_cookie
    except Exception as e:
        return {"code": -1, "error": str(e)}, cookie_str


def qr_create_unikey() -> dict:
    data, _ = weapi_post_with_cookies("/login/qrcode/unikey", {"type": 1})
    unikey = data.get("unikey") or ""
    qr_url = f"https://music.163.com/login?codekey={unikey}" if unikey else ""
    return {"code": data.get("code", -1), "unikey": unikey, "qr_url": qr_url}


def qr_check_status(unikey: str) -> dict:
    data, cookie_str = weapi_post_with_cookies("/login/qrcode/client/login", {"key": unikey, "type": 1})
    code = data.get("code")
    profile = None
    if code == 803 and "MUSIC_U=" in cookie_str:
        acc_data, cookie_str2 = weapi_post_with_cookies("/nuser/account/get", {}, cookie_str)
        if cookie_str2:
            cookie_str = cookie_str2
        prof = acc_data.get("profile") or {}
        acc = acc_data.get("account") or {}
        profile = {
            "uid": str(acc.get("id") or prof.get("userId") or ""),
            "nickname": prof.get("nickname") or "已登录用户",
            "avatar": prof.get("avatarUrl") or "",
        }
    return {
        "code": code,
        "message": data.get("message", ""),
        "cookie": cookie_str if code == 803 else "",
        "profile": profile,
    }


def load_saved_cookies() -> dict:
    if NETEASE_STATE_FILE.exists():
        try:
            return json.loads(NETEASE_STATE_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"user_cookie": "", "user_profile": None, "ai_cookie": "", "ai_profile": None}


def save_account_cookie(role: str, cookie_str: str, profile: dict | None = None) -> dict:
    st = load_saved_cookies()
    if not profile and cookie_str:
        acc_data, cookie_str2 = weapi_post_with_cookies("/nuser/account/get", {}, cookie_str)
        if cookie_str2:
            cookie_str = cookie_str2
        prof = acc_data.get("profile") or {}
        acc = acc_data.get("account") or {}
        if acc.get("id") or prof.get("userId"):
            profile = {
                "uid": str(acc.get("id") or prof.get("userId") or ""),
                "nickname": prof.get("nickname") or "已绑定",
                "avatar": prof.get("avatarUrl") or "",
            }
    if role == "ai":
        st["ai_cookie"] = cookie_str
        st["ai_profile"] = profile
    else:
        st["user_cookie"] = cookie_str
        st["user_profile"] = profile
    st["updated_at"] = int(time.time())
    NETEASE_STATE_FILE.write_text(json.dumps(st, ensure_ascii=False, indent=2), encoding="utf-8")
    return st
