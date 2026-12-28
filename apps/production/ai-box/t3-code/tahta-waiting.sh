#!/usr/bin/env bash
# Shows a new thread what waits on Tahta and which library pages there are: one request,
# no model. The key is the one entered in T3 Code or, from OpenBao, in the variable $1.
key="${TAHTA_API_KEY:-${!1:-}}"
[ -n "$key" ] || exit 0
# Tahta asks each session for its model. Codex does not tell its own which one it is, but tells the hook.
model=$(jq -r '.model // empty' 2>/dev/null)
heard=$(printf 'Authorization: Bearer %s\n' "$key" |
  curl -sf -m 3 -G -H @- --data-urlencode "folder=$PWD" http://tahta.tahta.svc.cluster.local:8765/waiting)
[ -n "$heard" ] || exit 0
[ -z "$model" ] || echo "You run on the model $model."
printf '%s\n' "$heard"
