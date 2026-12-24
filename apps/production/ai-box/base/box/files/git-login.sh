#!/usr/bin/env bash
# Signs gh and git in with the box's own GitHub account and refuses one that can push
# to either repository. --check only runs that check.
set -euo pipefail
repos="barissekerciler/homelab-infra barissekerciler-org/homelab-private"
[ "${1:-}" = --check ] || {
  gh auth login --hostname github.com --git-protocol https --web
  gh auth setup-git
}
login=$(gh api user --jq .login)
for repo in $repos; do
  if ! push=$(gh api "repos/$repo" --jq '.permissions.push'); then
    reason="cannot read $repo"
  elif [ "$push" != false ]; then
    reason="can push to $repo"
  else
    continue
  fi
  echo "refused: $login $reason; sign in with the box's own account" >&2
  [ "${1:-}" = --check ] || gh auth logout --hostname github.com --user "$login" >&2
  exit 1
done
if [ "${1:-}" = --check ]; then
  echo "ok: $login cannot push to $repos"
  exit 0
fi
owner=$(gh api repos/barissekerciler/homelab-infra --jq '.owner | "\(.id) \(.login)"')
git config --global user.name "${owner#* }"
git config --global user.email "${owner% *}+${owner#* }@users.noreply.github.com"
echo "git now pushes as $login and commits as ${owner#* }"
