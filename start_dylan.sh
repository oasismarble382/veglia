#!/bin/sh
set -e
echo "=== [1/3] Preparing environment ==="
if ! command -v git >/dev/null 2>&1; then
  sed -i 's/dl-cdn.alpinelinux.org/mirrors.aliyun.com/g' /etc/apk/repositories || true
  apk add --no-cache git
fi
echo "=== [2/3] Cloning dylan-heartbeat ==="
rm -rf /tmp/hb
git clone https://ghfast.top/https://github.com/oasismarble382/dylan-heartbeat.git /tmp/hb || git clone https://github.com/oasismarble382/dylan-heartbeat.git /tmp/hb
cd /tmp/hb
echo "=== [3/3] Installing dependencies & starting ==="
npm install --omit=dev --registry=https://registry.npmmirror.com
exec node railway_start.js
