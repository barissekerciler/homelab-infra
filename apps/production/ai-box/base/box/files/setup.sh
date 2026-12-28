# Sourced by the box's start.sh: tools, the work folder and Tahta's webhook.

command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/0.14.0/install.sh | UV_NO_MODIFY_PATH=1 sh
command -v uv >/dev/null || { echo "uv is missing" >&2; exit 1; }
if [ ! -x "$HOME/.local/node/bin/node" ]; then
  base=https://nodejs.org/dist/v24.24.0
  tmp=$(mktemp -d)
  curl -fsSL "$base/SHASUMS256.txt" -o "$tmp/SHASUMS256.txt" || exit 1
  file=$(awk '/linux-x64\.tar\.xz$/ {print $2}' "$tmp/SHASUMS256.txt")
  curl -fsSL "$base/$file" -o "$tmp/$file" || exit 1
  (cd "$tmp" && grep " $file\$" SHASUMS256.txt | sha256sum -c --quiet -) || exit 1
  mkdir -p "$HOME/.local/node"
  tar -xJf "$tmp/$file" --strip-components=1 -C "$HOME/.local/node" || exit 1
  rm -rf "$tmp"
fi
command -v mise >/dev/null || curl -fsSL https://mise.run | MISE_VERSION=v2026.12.11 sh
command -v mise >/dev/null || { echo "mise is missing" >&2; exit 1; }
tools=$(sed 's/#.*//' /opt/box/mise-tools.txt | xargs)
# One failed tool keeps mise from activating the others, so then one by one.
mise use -g -y $tools || for tool in $tools; do
  mise use -g -y "$tool" || echo "mise could not install $tool" >&2
done
# `mise use` keeps an installed version that fits the prefix.
mise upgrade -y || echo "mise could not upgrade every tool" >&2
# git calls gh by its full path, which changes with every gh release.
! gh auth token >/dev/null 2>&1 || gh auth setup-git
[ -f "$HOME/.ssh/id_ed25519" ] || ssh-keygen -q -t ed25519 -N '' -C "$BOX@homelab" -f "$HOME/.ssh/id_ed25519"

dir="$HOME/$HOSTNAME"
mkdir -p "$dir"
cd "$dir" || exit 1

# Tahta wakes sessions through this webhook.
while true; do node /opt/box/wake.mjs; sleep 10; done &
