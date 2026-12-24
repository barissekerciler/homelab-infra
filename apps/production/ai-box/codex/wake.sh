#!/usr/bin/env bash
# Continues the session $1, or starts one if it is empty, with the prompt $2.
cd "$HOME/$HOSTNAME" || exit 1
if [ -n "$1" ]; then
  exec codex queue --thread "$1" --resume --message "$2"
fi
exec timeout 30m codex exec --skip-git-repo-check "$2"
