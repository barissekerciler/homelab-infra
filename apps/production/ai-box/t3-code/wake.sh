#!/usr/bin/env bash
# Gives the prompt $2 to the thread $1, or to a new thread of the agent $3 if it is empty.
set -o pipefail
cd "$HOME/$HOSTNAME" || exit 1
if [ -n "$1" ]; then
  printf '%s' "$2" | t3 thread send "$1" -
  exit
fi
case "$3" in
  t3-homelab-claude) provider=claudeAgent ;;
  t3-homelab-codex) provider=codex ;;
  t3-homelab-antigravity) provider=antigravity ;;
  t3-homelab-grok) provider=cursor ;;
  t3-homelab-opencode) provider=opencode ;;
  *) echo "no agent $3 here" >&2; exit 1 ;;
esac
# T3 Code wants a model with the agent: the one of its newest thread here.
model=$(t3 thread list --json | jq -r --arg p "$provider" 'first(.[] | select(.providerInstanceId == $p) | .model) // empty')
[ -n "$model" ] || { echo "$provider has no thread in $PWD yet; start one in T3 Code" >&2; exit 1; }
printf '%s' "$2" | t3 thread start . - --provider "$provider" --model "$model"
