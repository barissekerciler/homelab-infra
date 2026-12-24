#!/usr/bin/env bash
# Continues the conversation $1, or starts one if it is empty, with the prompt $2.
cd "$HOME/$HOSTNAME" || exit 1
args=()
[ -z "$1" ] || args=(--conversation "$1")
exec timeout 30m agy "${args[@]}" --dangerously-skip-permissions -p "$2"
