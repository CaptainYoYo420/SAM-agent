#!/bin/bash
set -u
SRC="$HOME/.config/google-chrome"
DST="$HOME/.config/chrome-cdp"
PORT=9222

if [ ! -d "$DST/Default" ]; then
  echo "[*] Cloning Chrome profile (minus caches)..."
  mkdir -p "$DST"
  if command -v rsync >/dev/null 2>&1; then
    rsync -a \
      --exclude 'Cache' --exclude 'Code Cache' --exclude 'GPUCache' \
      --exclude 'Service Worker' --exclude 'Crashpad' \
      --exclude 'component_crx_cache' --exclude 'extensions_crx_cache' \
      --exclude 'BrowserMetrics' --exclude 'ShaderCache' --exclude 'GrShaderCache' \
      "$SRC/" "$DST/" 2>/dev/null
  else
    cp -a "$SRC/." "$DST/" 2>/dev/null
  fi
  echo "[+] Profile cloned"
fi

if curl -s --max-time 1 "http://localhost:$PORT/json/version" >/dev/null 2>&1; then
  echo "[=] CDP already alive on $PORT"
  curl -s "http://localhost:$PORT/json/version"
  exit 0
fi

echo "[*] Launching Chrome with CDP on $PORT"
nohup google-chrome --remote-debugging-port=$PORT --user-data-dir="$DST" \
  --no-first-run --no-default-browser-check --restore-last-session \
  > /tmp/chrome-cdp.log 2>&1 &

i=0
while [ $i -lt 30 ]; do
  sleep 0.6
  if curl -s --max-time 1 "http://localhost:$PORT/json/version" >/dev/null 2>&1; then
    echo "[+] CDP up:"
    curl -s "http://localhost:$PORT/json/version"
    exit 0
  fi
  i=$((i+1))
done
echo "[!] CDP did not come up. Log tail:"
tail -20 /tmp/chrome-cdp.log
exit 1
