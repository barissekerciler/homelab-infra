# Sourced by every box's start.sh: tools, the work folder and Tahta's webhook.

packages=$(sed 's/#.*//' /opt/box/packages.txt "$HOME/.apt-packages" 2>/dev/null | xargs)
sudo apt-get update -qq || echo "apt-get update reported errors" >&2
sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends $packages >/dev/null \
  || echo "apt-get install failed; continuing with what is installed" >&2

command -v uv >/dev/null || curl -LsSf https://astral.sh/uv/0.14.0/install.sh | UV_NO_MODIFY_PATH=1 sh || exit 1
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
command -v mise >/dev/null || curl -fsSL https://mise.run | MISE_VERSION=v2026.12.11 sh || exit 1
mise use -g -y $(sed 's/#.*//' /opt/box/mise-tools.txt | xargs) \
  || echo "mise could not install every tool" >&2
[ -f "$HOME/.ssh/id_ed25519" ] || ssh-keygen -q -t ed25519 -N '' -C "$BOX@homelab" -f "$HOME/.ssh/id_ed25519"

dir="$HOME/$HOSTNAME"
mkdir -p "$dir"
cd "$dir" || exit 1

# Tahta wakes sessions through this webhook.
while true; do node /opt/box/wake.mjs; sleep 10; done &
