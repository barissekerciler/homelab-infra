#!/usr/bin/env bash
# Continues the session $1, or starts one if it is empty, with the prompt $2.
cd "$HOME/$HOSTNAME" || exit 1
args=()
if [ -n "$1" ]; then
  args=(--resume "$1")
  status=$(claude agents --json | jq -r --arg id "$1" 'first(.[] | select(.sessionId == $id) | .status) // empty')
  case "$status" in
    "") ;;
    # Two processes must not write to one session.
    idle) args+=(--fork-session) ;;
    *) echo "the session is working"; exit 75 ;;
  esac
fi
exec timeout 30m claude -p "$2" --permission-mode "${CLAUDE_PERMISSION_MODE:-default}" "${args[@]}"
