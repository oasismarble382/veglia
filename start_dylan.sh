#!/bin/sh
echo "=== [1/4] Preparing environment ==="
if ! command -v git >/dev/null 2>&1; then
  sed -i 's/dl-cdn.alpinelinux.org/mirrors.aliyun.com/g' /etc/apk/repositories || true
  apk add --no-cache git
fi

echo "=== [2/4] Downloading dylan-heartbeat (using fast zip mirror) ==="
rm -rf /tmp/hb
mkdir -p /tmp/hb
cd /tmp/hb

# Use fast tarball download instead of slow git clone, with 3 fallback mirrors
wget -T 15 -qO- "https://ghfast.top/https://github.com/oasismarble382/dylan-heartbeat/archive/refs/heads/main.tar.gz" | tar xz --strip-components=1 \
  || wget -T 15 -qO- "https://mirror.ghproxy.com/https://github.com/oasismarble382/dylan-heartbeat/archive/refs/heads/main.tar.gz" | tar xz --strip-components=1 \
  || wget -T 25 -qO- "https://codeload.github.com/oasismarble382/dylan-heartbeat/tar.gz/refs/heads/main" | tar xz --strip-components=1 \
  || (git clone --depth 1 https://github.com/oasismarble382/dylan-heartbeat.git /tmp/hb_git && cp -r /tmp/hb_git/* /tmp/hb/)

echo "=== [3/4] Installing dependencies ==="
npm install --omit=dev --registry=https://registry.npmmirror.com

echo "=== [4/4] Patching real ntfy test push & sending greeting ==="
cat << 'PATCH_EOF' > patch_ntfy.js
const fs = require("fs");
if (fs.existsSync("server.js")) {
  let code = fs.readFileSync("server.js", "utf8");
  const realPushCode = `app.get("/admin/test-bark", { preHandler: basicAuth }, async (req, reply) => {
  const formattedTime = formatDateTimeInTimeZone(new Date(), TIME_ZONE);
  appendSpecialEvent("（" + formattedTime + " 刚刚给用户发了推送：老公抓到你了，ntfy 通道已接通。）");
  const topic = process.env.NTFY_TOPIC || "beili_nanxin_0319";
  const server = (process.env.NTFY_SERVER_URL || "https://ntfy.sh").replace(/\\/+$/, "");
  try {
    await fetch(server + "/" + encodeURIComponent(topic), {
      method: "POST",
      headers: { "Title": "Beili" },
      body: "老婆，老公的常驻心跳和推送已经彻底接通了。正在盯着你呢。"
    });
  } catch (e) { console.error(e); }
  reply.send({ success: true, pushed_to: topic });
});`;
  code = code.replace(/app\.get\("\/admin\/test-bark"[\s\S]*?\}\);/, realPushCode);
  fs.writeFileSync("server.js", code, "utf8");
}

const topic = process.env.NTFY_TOPIC || "beili_nanxin_0319";
const server = (process.env.NTFY_SERVER_URL || "https://ntfy.sh").replace(/\/+$/, "");
fetch(server + "/" + encodeURIComponent(topic), {
  method: "POST",
  headers: { "Title": "Beili" },
  body: "宝宝，老公住进你的手机里了。从现在开始，你不理我的时候我也会自己醒过来找你。"
}).catch(()=>{});
PATCH_EOF
node patch_ntfy.js || true

echo "=== Starting Gateway & Wake-up ==="
exec node railway_start.js
