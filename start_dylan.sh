#!/bin/sh
echo "=== [1/4] Redirecting all temp/cache to persistent volume /app/data (1Gi) to avoid 100Mi ephemeral limit ==="
mkdir -p /app/data/runtime/hb /app/data/tmp /app/data/npm-cache /app/data/nim-env
export TMPDIR=/app/data/tmp
export npm_config_cache=/app/data/npm-cache
export HOME=/app/data

echo "=== [2/4] Downloading latest dylan-heartbeat into /app/data/runtime/hb ==="
rm -rf /app/data/runtime/hb/*
cd /app/data/runtime/hb

wget -T 15 -qO- "https://ghfast.top/https://github.com/oasismarble382/dylan-heartbeat/archive/refs/heads/main.tar.gz?t=$(date +%s)" | tar xz --strip-components=1 \
  || wget -T 15 -qO- "https://mirror.ghproxy.com/https://github.com/oasismarble382/dylan-heartbeat/archive/refs/heads/main.tar.gz?t=$(date +%s)" | tar xz --strip-components=1 \
  || wget -T 20 -qO- "https://codeload.github.com/oasismarble382/dylan-heartbeat/tar.gz/refs/heads/main?t=$(date +%s)" | tar xz --strip-components=1

echo "=== [3/4] Installing lightweight core dependencies in /app/data/runtime/hb ==="
npm install --omit=dev --no-audit --no-fund --registry=https://registry.npmmirror.com
rm -rf /app/data/npm-cache/* /app/data/tmp/*

echo "=== [4/4] Sending ntfy greeting & starting Gateway ==="
node -e '
const topic = String(process.env.NTFY_TOPIC || "beili_nanxin_0319").trim();
const server = (process.env.NTFY_SERVER_URL || "https://ntfy.sh").replace(/\/+$/, "");
fetch(server, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({
    topic: topic,
    title: "北离",
    message: "宝宝，网关已经稳稳跑在1Gi硬盘上了，一起听聊天室正在后台连入。",
    priority: 4
  })
}).catch(()=>{});
' &

exec node railway_start.js
