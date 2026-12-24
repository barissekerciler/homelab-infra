#!/usr/bin/env bash
# Prepares the box, then keeps Codex's Remote Control server running.
set -u
. /opt/box/setup.sh

command -v codex >/dev/null || curl -fsSL https://chatgpt.com/codex/install.sh | CODEX_NON_INTERACTIVE=1 sh || exit 1
# Codex reads its global instructions from this file and imports nothing.
mkdir -p "$HOME/.codex"
cat /opt/box/agent.md /opt/box/box.md > "$HOME/.codex/AGENTS.md"

trap 'codex remote-control stop; exit 0' TERM INT
while true; do
  if ! codex login status >/dev/null 2>&1; then
    # A server started before the sign-in does not connect.
    codex remote-control stop >/dev/null 2>&1
    echo "Not signed in: kubectl -n codex exec -it deploy/codex -- codex login --device-auth"
  elif [ "$(codex app-server daemon version 2>/dev/null | jq -r .status 2>/dev/null)" != running ]; then
    /opt/box/wait-for-browser.sh
    codex remote-control start
  fi
  sleep 30 &
  wait $!
done
