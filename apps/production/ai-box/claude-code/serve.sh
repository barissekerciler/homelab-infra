#!/usr/bin/env bash
# Runs in the tmux session "claude". To sign in or answer a first-run
# question:
#   kubectl -n claude-code exec -it deploy/claude-code -- tmux attach -t claude
# and detach again with Ctrl-b d.
cd "$HOME/$HOSTNAME" || exit 1
while true; do
  /opt/box/wait-for-browser.sh
  if claude auth status >/dev/null 2>&1; then
    claude remote-control --permission-mode "${CLAUDE_PERMISSION_MODE:-default}"
  else
    echo "Not signed in: choose the Claude subscription login, then /exit."
    claude
  fi
  echo "Claude exited; starting again in 10 s."
  sleep 10
done
