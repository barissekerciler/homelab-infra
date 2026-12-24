#!/usr/bin/env bash
# Prepares the box, then keeps Claude Code's Remote Control server running in tmux,
# the terminal that sign-in and first-run questions need.
set -u
. /opt/box/setup.sh
command -v tmux >/dev/null || { echo "tmux is missing" >&2; exit 1; }

# Installed once on the home volume, where it updates itself.
command -v claude >/dev/null || curl -fsSL https://claude.ai/install.sh | bash || exit 1
mkdir -p "$HOME/.claude"
for file in agent.md box.md; do
  grep -qxF "@/opt/box/$file" "$HOME/.claude/CLAUDE.md" 2>/dev/null || echo "@/opt/box/$file" >> "$HOME/.claude/CLAUDE.md"
done
# Commits may name Claude as co-author; PRs and session links stay off.
settings="$HOME/.claude/settings.json"
[ -s "$settings" ] || echo '{}' > "$settings"
if jq '.attribution = {"pr": "", "sessionUrl": false}' "$settings" > "$settings.new"; then
  mv "$settings.new" "$settings"
else
  echo "could not set attribution" >&2
fi
claude mcp remove -s user playwright >/dev/null 2>&1
claude mcp add -s user --transport http playwright \
  "http://$BROWSER_HOST/mcp" >/dev/null \
  || echo "could not add the playwright MCP server" >&2
claude mcp remove -s user tahta >/dev/null 2>&1
claude mcp add -s user --transport http tahta \
  http://tahta.tahta.svc.cluster.local:8765/mcp/ \
  --header "Authorization: Bearer $TAHTA_KEY" >/dev/null \
  || echo "could not add the tahta MCP server" >&2
# With nobody attached to tmux the trust question would wait forever.
if [ -f "$HOME/.claude.json" ]; then
  jq --arg d "$dir" '.projects[$d].hasTrustDialogAccepted = true' "$HOME/.claude.json" > "$HOME/.claude.json.new" \
    && mv "$HOME/.claude.json.new" "$HOME/.claude.json"
fi

tmux new-session -d -s claude -x 200 -y 50 -c "$dir" /opt/box/serve.sh
trap 'tmux kill-server; exit 0' TERM INT
while tmux has-session -t claude 2>/dev/null; do
  sleep 10 &
  wait $!
done
echo "tmux session ended" >&2
exit 1
