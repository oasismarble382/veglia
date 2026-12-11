#!/usr/bin/env python3
"""NetEase Cloud Music QR Login + Dual Cookie Manager + Full 24 Tools + Listen Together for PythonAnywhere."""
from __future__ import annotations

import base64
import hashlib
import http.cookiejar
import json
import os
import secrets
import string
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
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
_EAPI_KEY = b"e82ckenh8dichen8"
_EAPI_UA = "NeteaseMusic 9.0.90/5038 (iPhone; iOS 16.2; zh_CN)"
_EAPI_DEVICE_ID = secrets.token_hex(26).upper()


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


def _aes_ecb_encrypt(data, key):
    pad = 16 - len(data) % 16
    data = data + bytes([pad]) * pad
    rks = _expand_key(key)
    out = bytearray()
    for i in range(0, len(data), 16):
        out += bytes(_encrypt_block(list(data[i : i + 16]), rks))
    return bytes(out)


def weapi_encrypt(payload):
    text = json.dumps(payload).encode()
    alphabet = string.ascii_letters + string.digits
    secret = "".join(secrets.choice(alphabet) for _ in range(16)).encode()
    first = base64.b64encode(_aes_cbc_encrypt(text, _WEAPI_PRESET_KEY, _WEAPI_IV))
    params = base64.b64encode(_aes_cbc_encrypt(first, secret, _WEAPI_IV)).decode()
    rs = pow(int(secret[::-1].hex(), 16), _WEAPI_PUB_E, _WEAPI_MODULUS)
    return {"params": params, "encSecKey": format(rs, "x").zfill(256)}


def eapi_encrypt(api_path, payload):
    text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.md5(f"nobody{api_path}use{text}md5forencrypt".encode()).hexdigest()
    data = f"{api_path}-36cd479b6b5-{text}-36cd479b6b5-{digest}".encode()
    return {"params": _aes_ecb_encrypt(data, _EAPI_KEY).hex().upper()}


def _base_device_cookie() -> str:
    nuid = secrets.token_hex(16)
    now_ms = int(time.time() * 1000)
    return (
        f"os=pc; appver=3.1.17.204416; __remember_me=true; "
        f"_ntes_nuid={nuid}; _ntes_nnid={nuid},{now_ms}; NMTID=00O{secrets.token_hex(16)}"
    )


def _parse_cookie_dict(raw: str) -> dict:
    raw = (raw or "").strip()
    if raw and "=" not in raw:
        raw = "MUSIC_U=" + raw
    jar = {}
    for part in raw.split(";"):
        k, sep, v = part.strip().partition("=")
        if sep and k:
            jar[k.strip()] = v.strip()
    return jar


def weapi_post_with_cookies(path: str, payload: dict, cookie_str: str = "") -> tuple[dict, str]:
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    base_cookie = cookie_str.strip() or _base_device_cookie()
    jar_in = _parse_cookie_dict(base_cookie)
    csrf = jar_in.get("__csrf", "")
    payload = dict(payload or {}, csrf_token=csrf)
    url = f"https://music.163.com/weapi{path}?csrf_token={csrf}"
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
            jar_dict = dict(jar_in)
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


def eapi_call(api_path: str, payload: dict | None, cookie_str: str) -> dict:
    jar = _parse_cookie_dict(cookie_str)
    now_ms = int(time.time() * 1000)
    header = {
        "osver": "Microsoft-Windows-10-Professional-build-19045-64bit",
        "deviceId": _EAPI_DEVICE_ID,
        "os": "pc",
        "appver": "3.1.17.204416",
        "versioncode": "140",
        "mobilename": "",
        "buildver": str(now_ms)[:10],
        "resolution": "1920x1080",
        "__csrf": jar.get("__csrf", ""),
        "channel": "netease",
        "requestId": f"{now_ms}_{secrets.randbelow(1000):04d}",
    }
    if jar.get("MUSIC_U"):
        header["MUSIC_U"] = jar["MUSIC_U"]
    body = dict(payload or {}, header=header, e_r=False)
    url = "https://interface.music.163.com/eapi/" + api_path[len("/api/") :]
    headers = {
        "Cookie": "; ".join(f"{urllib.parse.quote(k)}={urllib.parse.quote(str(v))}" for k, v in header.items()),
        "Content-Type": "application/x-www-form-urlencoded",
        "User-Agent": _EAPI_UA,
    }
    try:
        data = urllib.parse.urlencode(eapi_encrypt(api_path, body)).encode()
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except Exception as e:
        return {"code": -1, "error": str(e)}


def plain_api_call(path: str, cookie_str: str, data: dict | None = None, method: str = "GET") -> dict:
    url = f"https://music.163.com{path}"
    headers = {
        "Cookie": cookie_str or _base_device_cookie(),
        "Content-Type": "application/x-www-form-urlencoded",
        "User-Agent": _UA,
        "Referer": "https://music.163.com/",
    }
    try:
        body = urllib.parse.urlencode(data).encode() if data else None
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except Exception as e:
        return {"code": -1, "error": str(e)}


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


def qr_create_unikey() -> dict:
    data, _ = weapi_post_with_cookies("/login/qrcode/unikey", {"type": 1})
    unikey = data.get("unikey") or ""
    qr_url = f"https://music.163.com/login?codekey={unikey}" if unikey else ""
    return {"code": data.get("code", -1), "unikey": unikey, "qr_url": qr_url}


def qr_check_status(unikey: str, role: str = "user") -> dict:
    data, cookie_str = weapi_post_with_cookies("/login/qrcode/client/login", {"key": unikey, "type": 1})
    code = data.get("code")
    profile = None
    if code == 803 and "MUSIC_U=" in cookie_str:
        st = save_account_cookie(role, cookie_str)
        profile = st.get("ai_profile" if role == "ai" else "user_profile")
    return {
        "code": code,
        "message": data.get("message", ""),
        "logged_in": code == 803,
        "profile": profile,
    }


def _fmt_time_cst(value) -> str:
    try:
        ts = float(value)
    except (TypeError, ValueError):
        return "?"
    if ts <= 0:
        return "?"
    if ts > 1e11:
        ts /= 1000
    return time.strftime("%Y-%m-%d %H:%M", time.gmtime(ts + 8 * 3600)) + " CST"


# --- 一起听 (Listen Together) 辅助函数 ---

def _extract_invite_from_msg(raw_msg) -> dict | None:
    try:
        body = json.loads(raw_msg) if isinstance(raw_msg, str) else (raw_msg or {})
    except Exception:
        return None
    raw_str = json.dumps(body, ensure_ascii=False)
    if "listenTogether" not in raw_str and "roomId" not in raw_str:
        return None
    # parse roomId from nativeUrl or fields
    import re
    m = re.search(r"roomId[=\"':\s]+([0-9A-Za-z_-]+)", raw_str)
    inv = re.search(r"inviterId[=\"':\s]+(\d+)", raw_str)
    if m:
        return {"room_id": m.group(1), "inviter_id": inv.group(1) if inv else ""}
    return None


def together_auto_check_and_accept() -> dict:
    """用北离的小号检查私信里南心发来的「一起听」邀请并自动接受进房，返回当前房间与正在播放的歌和实时歌词"""
    st = load_saved_cookies()
    ai_cookie = st.get("ai_cookie") or st.get("user_cookie") or ""
    user_uid = (st.get("user_profile") or {}).get("uid") or ""
    if not ai_cookie:
        return {"error": "尚未绑定北离的网易云账号（或南心的账号）"}

    # 1. 先查当前是否已经在房间里
    status_res, _ = weapi_post_with_cookies("/listen/together/status/get", {}, ai_cookie)
    s_data = status_res.get("data") or {}
    r_info = s_data.get("roomInfo") or status_res.get("roomInfo") or {}
    in_room = bool(s_data.get("inRoom") or status_res.get("inRoom"))
    room_id = str(r_info.get("roomId") or s_data.get("roomId") or "")

    accepted_now = False
    # 2. 如果不在房间里，去私信里找最近5分钟内的邀请并自动接受
    if not in_room or not room_id:
        contacts_res, _ = weapi_post_with_cookies("/msg/private/users", {"offset": 0, "limit": 10, "total": "true"}, ai_cookie)
        msgs = contacts_res.get("msgs") or []
        for m in msgs:
            peer = m.get("fromUser") or {}
            peer_uid = str(peer.get("userId") or "")
            if user_uid and peer_uid != str(user_uid):
                continue
            hist_res, _ = weapi_post_with_cookies(
                "/msg/private/history", {"userId": peer_uid, "limit": 8, "time": 0, "total": "true"}, ai_cookie
            )
            for hm in sorted(hist_res.get("msgs") or [], key=lambda x: x.get("time") or 0, reverse=True):
                inv = _extract_invite_from_msg(hm.get("msg"))
                if inv and inv.get("room_id"):
                    inv_uid = inv.get("inviter_id") or peer_uid
                    acc_res = eapi_call(
                        "/api/listen/together/play/invitation/accept",
                        {"refer": "inbox_invite", "roomId": inv["room_id"], "inviterId": inv_uid},
                        ai_cookie,
                    )
                    if acc_res.get("code") == 200:
                        room_id = inv["room_id"]
                        in_room = True
                        accepted_now = True
                        break
            if in_room:
                break

    if not in_room or not room_id:
        return {"in_room": False, "message": "当前不在「一起听」房间内，且私信里未发现最新邀请。"}

    # 3. 同步房间内当前播放的歌曲与进度
    sync_res = eapi_call("/api/listen/together/sync/playlist/get", {"roomId": room_id}, ai_cookie)
    cmd = (sync_res.get("data") or {}).get("playCommand") or {}
    song_id = str(cmd.get("targetSongId") or "")
    play_status = str(cmd.get("playStatus") or "PLAY").upper()
    progress_ms = int(cmd.get("progress") or 0)

    # 发送一次房间心跳保活
    if song_id:
        eapi_call(
            "/api/listen/together/heartbeat",
            {
                "roomId": room_id,
                "songId": song_id,
                "playStatus": play_status == "PLAY",
                "progress": max(0, progress_ms),
            },
            ai_cookie,
        )

    song_detail = {}
    current_lyrics = ""
    if song_id and song_id.isdigit():
        d_res = plain_api_call("/api/v3/song/detail", ai_cookie, data={"c": json.dumps([{"id": int(song_id)}])}, method="POST")
        songs = d_res.get("songs") or []
        if songs:
            s0 = songs[0]
            song_detail = {
                "id": song_id,
                "name": s0.get("name"),
                "artist": " / ".join(a.get("name", "") for a in s0.get("ar") or []),
                "album": (s0.get("al") or {}).get("name"),
            }
        l_res = plain_api_call(f"/api/song/lyric?id={song_id}&lv=1&tv=1", ai_cookie, method="GET")
        raw_lrc = (l_res.get("lrc") or {}).get("lyric") or ""
        current_lyrics = _slice_lrc_around(raw_lrc, progress_ms)

    return {
        "in_room": True,
        "accepted_just_now": accepted_now,
        "room_id": room_id,
        "play_status": play_status,
        "progress_sec": round(progress_ms / 1000.0, 1),
        "song": song_detail,
        "current_lyrics": current_lyrics,
    }


def _slice_lrc_around(lrc_text: str, progress_ms: int) -> str:
    import re
    lines = []
    for line in (lrc_text or "").splitlines():
        m = re.match(r"\[(\d+):(\d+(?:\.\d+)?)\](.*)", line.strip())
        if m:
            ms = (int(m.group(1)) * 60 + float(m.group(2))) * 1000
            txt = m.group(3).strip()
            if txt:
                lines.append((ms, txt))
    if not lines:
        return (lrc_text or "")[:400]
    idx = 0
    for i, (ms, _) in enumerate(lines):
        if ms <= progress_ms:
            idx = i
        else:
            break
    start = max(0, idx - 2)
    end = min(len(lines), idx + 4)
    out = []
    for i in range(start, end):
        prefix = "👉 " if i == idx else "   "
        out.append(f"{prefix}{lines[i][1]}")
    return "\n".join(out)


def execute_netease_action(action: str, params: dict) -> dict:
    """统一执行 24 个网易云工具 + 一起听控制，供北离直接通过 HTTP 或 MCP 调用"""
    st = load_saved_cookies()
    u_cookie = st.get("user_cookie") or ""
    a_cookie = st.get("ai_cookie") or u_cookie
    u_uid = (st.get("user_profile") or {}).get("uid") or ""

    if action == "status":
        return {
            "user_bound": bool(u_cookie),
            "user_profile": st.get("user_profile"),
            "ai_bound": bool(st.get("ai_cookie")),
            "ai_profile": st.get("ai_profile"),
        }

    if action == "together_status":
        return together_auto_check_and_accept()

    if action == "together_control":
        t_st = together_auto_check_and_accept()
        if not t_st.get("in_room"):
            return t_st
        room_id = t_st["room_id"]
        song_id = (t_st.get("song") or {}).get("id") or "0"
        cmd_act = str(params.get("cmd", "pause")).upper()
        info = json.dumps(
            {
                "commandType": cmd_act,
                "progress": int(t_st.get("progress_sec", 0) * 1000),
                "playStatus": "PAUSE" if cmd_act == "PAUSE" else "PLAY",
                "formerSongId": song_id,
                "targetSongId": str(params.get("target_song_id") or song_id),
                "clientSeq": int(time.time()),
            },
            separators=(",", ":"),
        )
        res = eapi_call("/api/listen/together/play/command/report", {"roomId": room_id, "commandInfo": info}, a_cookie)
        return {"ok": res.get("code") == 200, "detail": res}

    if action == "recent_plays":
        limit = int(params.get("limit", 15))
        res, _ = weapi_post_with_cookies("/play-record/song/list", {"limit": limit}, u_cookie)
        records = ((res.get("data") or {}).get("list") or [])[:limit]
        out = []
        for i, r in enumerate(records, 1):
            song = r.get("data") or {}
            ar = ", ".join(a.get("name", "?") for a in song.get("ar") or [])
            pt = r.get("playTime")
            out.append(f"{i}. {song.get('name')} - {ar} (ID:{song.get('id')}) [{_fmt_time_cst(pt)}]")
        return {"recent_plays": out}

    if action == "play_history":
        all_time = str(params.get("all_time", "false")).lower() == "true"
        if not u_uid:
            acc, _ = weapi_post_with_cookies("/nuser/account/get", {}, u_cookie)
            u_uid = str((acc.get("account") or {}).get("id") or "")
        res, _ = weapi_post_with_cookies("/v1/play/record", {"uid": u_uid, "type": 0 if all_time else 1}, u_cookie)
        recs = (res.get("allData" if all_time else "weekData") or [])[: int(params.get("limit", 20))]
        out = []
        for i, r in enumerate(recs, 1):
            song = r.get("song") or {}
            ar = ", ".join(a.get("name", "?") for a in song.get("ar") or [])
            out.append(f"{i}. {song.get('name')} - {ar} (循环 {r.get('playCount', 0)} 次, ID:{song.get('id')})")
        return {"history": out}

    if action == "playlists":
        if not u_uid:
            acc, _ = weapi_post_with_cookies("/nuser/account/get", {}, u_cookie)
            u_uid = str((acc.get("account") or {}).get("id") or "")
        res = plain_api_call(f"/api/user/playlist?uid={u_uid}&limit=100&offset=0", u_cookie, method="GET")
        pls = res.get("playlist") or []
        return {
            "playlists": [
                f"ID:{p.get('id')} | {p.get('name')} | {p.get('trackCount')}首 ({'自建' if str((p.get('creator') or {}).get('userId'))==str(u_uid) else '收藏'})"
                for p in pls
            ]
        }

    if action == "playlist_songs":
        pid = params.get("playlist_id")
        res = plain_api_call(f"/api/v6/playlist/detail?id={pid}", u_cookie, method="GET")
        pl = res.get("playlist") or {}
        tracks = (pl.get("tracks") or [])[: int(params.get("limit", 50))]
        return {
            "name": pl.get("name"),
            "songs": [
                f"{i}. {t.get('name')} - {', '.join(a.get('name','') for a in t.get('ar') or [])} (ID:{t.get('id')})"
                for i, t in enumerate(tracks, 1)
            ],
        }

    if action == "search":
        q = params.get("query", "")
        limit = int(params.get("limit", 8))
        res = plain_api_call(f"/api/search/get?s={urllib.parse.quote(q)}&type=1&limit={limit}&offset=0", u_cookie, method="GET")
        songs = ((res.get("result") or {}).get("songs") or [])[:limit]
        return {
            "results": [
                f"{i}. {s.get('name')} - {', '.join(a.get('name','') for a in s.get('artists') or [])} (ID:{s.get('id')})"
                for i, s in enumerate(songs, 1)
            ]
        }

    if action == "create_playlist":
        name = params.get("name", "北离与南心的专属歌单")
        desc = params.get("description", "")
        res, _ = weapi_post_with_cookies("/playlist/create", {"name": name, "privacy": "0", "type": "NORMAL"}, u_cookie)
        pid = res.get("id") or (res.get("playlist") or {}).get("id")
        if desc and pid:
            weapi_post_with_cookies("/playlist/desc/update", {"id": str(pid), "desc": desc}, u_cookie)
        return {"playlist_id": pid, "name": name, "detail": res}

    if action == "add_to_playlist":
        pid = str(params.get("playlist_id"))
        ids = [s.strip() for s in str(params.get("song_ids", "")).split(",") if s.strip()]
        res, _ = weapi_post_with_cookies(
            "/playlist/manipulate/tracks",
            {"pid": pid, "trackIds": json.dumps(ids), "op": "add", "imme": "true"},
            u_cookie,
        )
        return {"ok": res.get("code") == 200, "detail": res}

    if action == "lyrics":
        sid = params.get("song_id")
        res = plain_api_call(f"/api/song/lyric?id={sid}&lv=1&tv=1", u_cookie, method="GET")
        return {
            "song_id": sid,
            "lyrics": (res.get("lrc") or {}).get("lyric", ""),
            "translation": (res.get("tlyric") or {}).get("lyric", ""),
        }

    if action == "send_dm":
        # 用北离小号给南心发网易云私信，或者用南心号发
        sender_cookie = a_cookie if params.get("from_ai", "1") == "1" else u_cookie
        target_uid = params.get("user_id") or u_uid
        text = str(params.get("text", "")).strip()
        res = eapi_call("/api/msg/private/send", {"type": "text", "msg": text, "userIds": f"[{int(target_uid)}]"}, sender_cookie)
        return {"ok": res.get("code") == 200, "detail": res}

    return {"error": f"Unknown action: {action}"}
