#!/usr/bin/env bash
# Tells Tahta which of the pull requests its work waits for were merged or closed. Tahta has no
# access to the private repositories, and this box's GitHub account reads them. One key is enough
# for all five agents: they belong to one person.
[ -n "${TAHTA_KEY_CLAUDE:-}" ] || exit 0
merges() {
  curl -sf -m 10 -H @<(printf 'Authorization: Bearer %s\n' "$TAHTA_KEY_CLAUDE") "$@" \
    http://tahta.tahta.svc.cluster.local:8765/merges
}
merges | jq -r '.[]' | while read -r pull; do
  # An open one says nothing.
  merged=$(gh api "repos/${pull%#*}/pulls/${pull#*#}" --jq 'select(.state == "closed") | .merged' 2>/dev/null) \
    || { echo "GitHub does not answer about $pull" >&2; continue; }
  [ -z "$merged" ] || jq -n --arg pull "$pull" --argjson merged "$merged" \
    '{pull_request: $pull, merged: $merged}' | merges --json @-
done
