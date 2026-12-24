#!/usr/bin/env bash
# Prepares the box, then keeps Antigravity's Remote Control running. The CLI's own
# daemon needs systemd; `--hub` is its server mode for containers.
set -u
. /opt/box/setup.sh

command -v agy >/dev/null || curl -fsSL https://antigravity.google/cli/install.sh | bash || exit 1
agy update || echo "agy update failed; continuing with the installed version" >&2
mkdir -p "$HOME/.gemini"
cat /opt/box/agent.md /opt/box/box.md > "$HOME/.gemini/GEMINI.md"
agy mcp add --type http playwright "http://$BROWSER_HOST/mcp" || echo "could not add the playwright MCP server" >&2
if [ -n "${TAHTA_KEY:-}" ]; then
  agy mcp add --type http --header "Authorization: Bearer $TAHTA_KEY" tahta \
    http://tahta.tahta.svc.cluster.local:8765/mcp/ || echo "could not add the tahta MCP server" >&2
fi

trap 'kill $(jobs -p) 2>/dev/null; exit 0' TERM INT
while true; do
  if agy login --status >/dev/null 2>&1; then
    /opt/box/wait-for-browser.sh
    # The printed address carries a sign-in token; keep it out of the log.
    agy --hub --remote-control > >(sed -u 's/#t=[^ ]*/#t=.../') 2>&1 &
    wait $!
    echo "agy exited; starting again in 10 s"
    sleep 10 &
  else
    echo "Not signed in: kubectl -n antigravity exec -it deploy/antigravity -- agy login --no-browser"
    sleep 30 &
  fi
  wait $!
done
