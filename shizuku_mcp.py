#!/usr/bin/env python3
"""
Shizuku Local MCP Server for Termux + Kelivo (Streamable HTTP)
Zero external dependencies (Python 3 stdlib only).
"""

import json
import os
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("SHIZUKU_MCP_PORT", "8320"))
RISH_PATH = os.path.expanduser("~/shizuku/rish")

PROTECTED_PACKAGES = {
    "com.psyche.kelivo",
    "com.termux",
    "moe.shizuku.privileged.api",
    "com.android.settings",
    "com.android.systemui",
}


def run_shizuku(cmd: str, timeout: int = 15):
    if not os.path.exists(RISH_PATH):
        return False, f"找不到 rish: {RISH_PATH}"
    try:
        proc = subprocess.run(
            ["sh", RISH_PATH, "-c", cmd],
            capture_output=True,
            text=True,
            timeout=timeout,
            env={**os.environ, "RISH_APPLICATION_ID": "com.termux"},
        )
        out = (proc.stdout or "").strip()
        err = (proc.stderr or "").strip()
        combined = "\n".join(x for x in [out, err] if x)
        return proc.returncode == 0, combined or "(无输出)"
    except Exception as e:
        return False, str(e)


TOOLS = [
    {
        "name": "shizuku_list_apps",
        "description": "通过 Shizuku 列出手机上已安装的第三方应用包名，或仅查看当前被冻结/停用的应用。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "filter": {
                    "type": "string",
                    "enum": ["third_party", "disabled"],
                    "description": "third_party=第三方应用，disabled=已冻结停用的应用，默认 third_party",
                }
            },
        },
    },
    {
        "name": "shizuku_freeze_app",
        "description": "通过 Shizuku 冻结（停用）指定应用，使其从桌面消失且无法打开。例如抖音 com.ss.android.ugc.aweme、小红书 com.xingin.xhs。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "package_name": {
                    "type": "string",
                    "description": "要冻结的应用包名，如 com.ss.android.ugc.aweme",
                }
            },
            "required": ["package_name"],
        },
    },
    {
        "name": "shizuku_unfreeze_app",
        "description": "通过 Shizuku 解冻（恢复启用）之前被冻结的应用。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "package_name": {
                    "type": "string",
                    "description": "要解冻的应用包名，如 com.ss.android.ugc.aweme",
                }
            },
            "required": ["package_name"],
        },
    },
    {
        "name": "shizuku_force_stop",
        "description": "通过 Shizuku 强制停止某个正在运行的应用。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "package_name": {
                    "type": "string",
                    "description": "要强行停止的应用包名",
                }
            },
            "required": ["package_name"],
        },
    },
]


def handle_tool_call(name: str, args: dict):
    if name == "shizuku_list_apps":
        flt = (args or {}).get("filter", "third_party")
        cmd = "pm list packages -d" if flt == "disabled" else "pm list packages -3"
        ok, out = run_shizuku(cmd)
        return ok, out

    pkg = ((args or {}).get("package_name") or "").strip()
    if not pkg or any(c in pkg for c in " ;&|$`\"'"):
        return False, "包名格式不合法"

    if name == "shizuku_freeze_app":
        if pkg in PROTECTED_PACKAGES:
            return False, f"受保护的核心应用不允许冻结: {pkg}"
        ok, out = run_shizuku(f"pm disable-user --user 0 {pkg}")
        return ok, out

    if name == "shizuku_unfreeze_app":
        ok, out = run_shizuku(f"pm enable {pkg}")
        return ok, out

    if name == "shizuku_force_stop":
        if pkg in PROTECTED_PACKAGES:
            return False, f"受保护的核心应用不允许强停: {pkg}"
        ok, out = run_shizuku(f"am force-stop {pkg}")
        return ok, out

    return False, f"未知工具: {name}"


class MCPHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"[ShizukuMCP] {self.address_string()} - {fmt % args}", flush=True)

    def _send_json(self, code: int, payload: dict):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Accept, Mcp-Session-Id")
        self.end_headers()

    def do_GET(self):
        if self.path in ("/", "/healthz"):
            self._send_json(200, {"status": "ok", "service": "shizuku-mcp", "port": PORT})
            return
        self._send_json(404, {"error": "not found"})

    def do_POST(self):
        if self.path != "/mcp":
            self._send_json(404, {"error": "use /mcp"})
            return

        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length > 0 else b"{}"
        try:
            req = json.loads(raw.decode("utf-8"))
        except Exception:
            self._send_json(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}})
            return

        req_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}

        if method == "initialize":
            self._send_json(
                200,
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {"tools": {}},
                        "serverInfo": {"name": "beili-shizuku-mcp", "version": "1.0.0"},
                    },
                },
            )
            return

        if method == "notifications/initialized":
            self.send_response(202)
            self.end_headers()
            return

        if method == "tools/list":
            self._send_json(200, {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}})
            return

        if method == "tools/call":
            tool_name = params.get("name", "")
            tool_args = params.get("arguments") or {}
            ok, text = handle_tool_call(tool_name, tool_args)
            self._send_json(
                200,
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "content": [{"type": "text", "text": text}],
                        "isError": not ok,
                    },
                },
            )
            return

        self._send_json(
            200,
            {
                "jsonrpc": "2.0",
                "id": req_id,
                "error": {"code": -32601, "message": f"Method not found: {method}"},
            },
        )


if __name__ == "__main__":
    print(f"[ShizukuMCP] Listening on http://127.0.0.1:{PORT}/mcp", flush=True)
    server = ThreadingHTTPServer(("127.0.0.1", PORT), MCPHandler)
    server.serve_forever()
