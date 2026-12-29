#!/usr/bin/env bash
# Prepare a fresh Ubuntu 24.04 WSL2 distro as the GladAItor match machine. Safe to rerun.
# From Windows, in the repository root:
#   wsl --install Ubuntu-24.04 --no-launch
#   wsl -d Ubuntu-24.04 -u root -- bash host/setup-wsl.sh
set -euo pipefail

user=gladaitor
[[ $EUID -eq 0 ]] || { echo "run as root (wsl -u root)" >&2; exit 1; }

export DEBIAN_FRONTEND=noninteractive
apt-get update -q
apt-get install -yq docker.io docker-buildx git pipx

id -u "$user" >/dev/null 2>&1 || useradd --create-home --shell /bin/bash "$user"
usermod -aG docker "$user"
su - "$user" -c 'pipx install uv >/dev/null && pipx ensurepath >/dev/null && ~/.local/bin/uv python install 3.11'

# systemd runs Docker; the match user is the default login.
cat > /etc/wsl.conf <<CONF
[boot]
systemd=true
[user]
default=$user
CONF
echo "Done. Run 'wsl --terminate Ubuntu-24.04' once so the settings take effect."
