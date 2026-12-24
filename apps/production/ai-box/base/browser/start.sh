#!/usr/bin/env bash
set -u
export DISPLAY=:99
mkdir -p /data/profile /data/output
rm -f /data/profile/SingletonLock /data/profile/SingletonCookie /data/profile/SingletonSocket

Xvfb :99 -screen 0 1440x960x24 -nolisten tcp &
sleep 2
x11vnc -display :99 -localhost -forever -shared -nopw -quiet -rfbport 5900 &
websockify --web /usr/share/novnc \
  --auth-plugin websockify.auth_plugins.ExpectOrigin \
  --auth-source "https://$SCREEN_HOST" \
  6080 localhost:5900 &

node /app/cli.js --host 0.0.0.0 --port 8931 \
  --allowed-hosts "$MCP_HOST" \
  --browser chromium --no-sandbox --user-data-dir /data/profile \
  --shared-browser-context --caps vision,pdf --viewport-size 1280x800 \
  --output-dir /data/output &

# Any part dying restarts the pod.
wait -n
echo "a browser process exited" >&2
exit 1
