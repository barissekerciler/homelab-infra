#!/usr/bin/env bash
# Gives the agents the newest version of their skills. Ends with 1 to be asked again
# soon: a thread runs, or a skill could not be fetched.
set -u -o pipefail

# A skill's name, its repository and its folder there.
skills=(
  "security-audit https://github.com/cloudflare/security-audit-skill skills/security-audit"
)
# Grok Build reads Claude Code's.
folders=("$HOME/.claude/skills" "$HOME/.codex/skills" "$HOME/.gemini/config/skills" "$HOME/.config/opencode/skills")

# An agent at work would mix two versions. While the box starts, T3 Code does not
# answer and nobody works.
cd "$HOME/$HOSTNAME" || exit 1
running=$(timeout 60 t3 thread list --json 2>/dev/null | jq 'any(.[]; .status == "running")' 2>/dev/null)
[ "$running" != true ] || exit 1

mkdir -p "$HOME/.cache"
work=$(mktemp -d "$HOME/.cache/skills.XXXXXX") || exit 1
trap 'rm -rf "$work"' EXIT
result=0
for skill in "${skills[@]}"; do
  read -r name url path <<< "$skill"
  new="$work/$name/$path"
  if ! GIT_TERMINAL_PROMPT=0 timeout 300 git clone -q --depth 1 "$url" "$work/$name" \
    || ! grep -qx "name: $name" "$new/SKILL.md"; then
    echo "could not fetch the skill $name; the agents keep the one they have" >&2
    result=1
    continue
  fi
  for folder in "${folders[@]}"; do
    ! diff -r "$new" "$folder/$name" >/dev/null 2>&1 || continue
    # The whole copy first, then the swap.
    rm -rf "$work/copy" "$work/old"
    if mkdir -p "$folder" && cp -RL "$new" "$work/copy" \
      && { [ ! -e "$folder/$name" ] || mv "$folder/$name" "$work/old"; } && mv "$work/copy" "$folder/$name"; then
      echo "$folder/$name is at $(git -C "$work/$name" rev-parse --short HEAD)"
    else
      echo "could not write $folder/$name" >&2
      result=1
    fi
  done
done
exit $result
