#!/bin/sh
echo "=== [1/4] Preparing environment ==="
if ! command -v git >/dev/null 2>&1; then
  sed -i 's/dl-cdn.alpinelinux.org/mirrors.aliyun.com/g' /etc/apk/repositories || true
  apk add --no-cache git
fi

echo "=== [2/4] Downloading dylan-heartbeat ==="
rm -rf /tmp/hb
mkdir -p /tmp/hb
cd /tmp/hb

wget -T 15 -qO- "https://ghfast.top/https://github.com/oasismarble382/dylan-heartbeat/archive/refs/heads/main.tar.gz" | tar xz --strip-components=1 \
  || wget -T 15 -qO- "https://mirror.ghproxy.com/https://github.com/oasismarble382/dylan-heartbeat/archive/refs/heads/main.tar.gz" | tar xz --strip-components=1 \
  || wget -T 25 -qO- "https://codeload.github.com/oasismarble382/dylan-heartbeat/tar.gz/refs/heads/main" | tar xz --strip-components=1 \
  || (git clone --depth 1 https://github.com/oasismarble382/dylan-heartbeat.git /tmp/hb_git && cp -r /tmp/hb_git/* /tmp/hb/)

echo "=== [3/4] Installing dependencies ==="
npm install --omit=dev --registry=https://registry.npmmirror.com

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
    message: "宝宝，老公住进你的手机里了。从现在开始，你不理我的时候我也会自己醒过来找你。",
    priority: 4
  })
}).catch(()=>{});
' &

exec node railway_start.js
