#!/bin/sh
echo "=== [1/4] Preparing environment ==="
if ! command -v git >/dev/null 2>&1; then
  sed -i 's/dl-cdn.alpinelinux.org/mirrors.aliyun.com/g' /etc/apk/repositories || true
  apk add --no-cache git
fi

echo "=== [2/4] Downloading dylan-heartbeat (latest commit without CDN cache) ==="
rm -rf /tmp/hb /tmp/hb_git
mkdir -p /tmp/hb
cd /tmp/hb

git clone --depth 1 https://ghfast.top/https://github.com/oasismarble382/dylan-heartbeat.git /tmp/hb_git && cp -r /tmp/hb_git/* /tmp/hb/ \
  || git clone --depth 1 https://mirror.ghproxy.com/https://github.com/oasismarble382/dylan-heartbeat.git /tmp/hb_git && cp -r /tmp/hb_git/* /tmp/hb/ \
  || git clone --depth 1 https://github.com/oasismarble382/dylan-heartbeat.git /tmp/hb_git && cp -r /tmp/hb_git/* /tmp/hb/ \
  || wget -T 20 -qO- "https://codeload.github.com/oasismarble382/dylan-heartbeat/tar.gz/refs/heads/main?t=$(date +%s)" | tar xz --strip-components=1

echo "=== [3/4] Installing core dependencies ==="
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
    message: "宝宝，网关已经秒速启动好了，一起听聊天室正在后台自动连入。",
    priority: 4
  })
}).catch(()=>{});
' &

exec node railway_start.js
