#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
test "$(id -un)" = ubuntu
src="$HOME/.local/share/kazuproxy-cdp"
unit=kazuproxy-public.service
if ! sudo systemctl is-active --quiet "$unit"; then
  if ! command -v iptables >/dev/null || ! command -v ip6tables >/dev/null; then sudo apt-get install -y iptables; fi
  command -v iptables
  command -v ip6tables
  if ! id kazucdp >/dev/null 2>&1; then
    sudo useradd --system --no-create-home --home-dir /var/lib/kazuproxy-public --shell /usr/sbin/nologin kazucdp
  fi
  test "$(getent passwd kazucdp | cut -d: -f6)" = /var/lib/kazuproxy-public
  dest=/opt/kazuproxy-public
  sudo install -d -m 755 "$dest"
  sudo cp -R "$src/venv" "$dest/"
  sudo cp "$src/"*.py "$dest/"
  sudo chmod -R u=rwX,go=rX "$dest"
  sudo install -m 600 "$src/service.env" /etc/kazuproxy-public.env
  sudo install -m 755 restrict-egress.sh "$dest/restrict-egress.sh"
  sudo tee "/etc/systemd/system/$unit" >/dev/null <<'UNIT'
[Unit]
Description=Kazuproxy isolated API
After=network-online.target
[Service]
User=kazucdp
StateDirectory=kazuproxy-public
WorkingDirectory=/opt/kazuproxy-public
EnvironmentFile=/etc/kazuproxy-public.env
ExecStartPre=+/opt/kazuproxy-public/restrict-egress.sh
ExecStartPre=/opt/kazuproxy-public/venv/bin/python check_cast.py
ExecStart=/opt/kazuproxy-public/venv/bin/python screencast_api.py
Restart=on-failure
RestartSec=10
UMask=0077
[Install]
WantedBy=multi-user.target
UNIT
  sudo systemctl daemon-reload
  systemctl --user stop kazuproxy-cdp
  if ! sudo systemctl start "$unit" || ! curl -fsS --retry 8 --retry-connrefused --retry-delay 1 http://127.0.0.1:18083/health; then
    sudo systemctl stop "$unit"
    systemctl --user start kazuproxy-cdp
    sudo journalctl -u "$unit" -n 12 --no-pager
    exit 1
  fi
  sudo systemctl enable "$unit"
  systemctl --user disable kazuproxy-cdp
fi
python3 connect-https.py
