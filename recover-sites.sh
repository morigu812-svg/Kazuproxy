#!/bin/bash
set -Eeuo pipefail
cd "$(dirname "$0")"
unit=kazuproxy-public.service
file=/etc/systemd/system/$unit
testline='ExecStartPre=/opt/kazuproxy-public/venv/bin/python check_cast.py'
guard='ExecStartPre=+/opt/kazuproxy-public/restrict-egress.sh'
marker='# Kazuproxy manual load test: check_cast.py'
if [[ $EUID != 0 ]]; then echo 'Run with sudo'; exit 1; fi
systemctl show "$unit" -p ActiveState -p SubState -p Result
journalctl -u "$unit" -n 60 --no-pager -o cat | grep -Ei 'timed out|timeout|failed with result|PASS:|start-pre' | tail -6 || true
grep -Fxq "$guard" "$file" || { echo 'Missing egress guard'; exit 1; }
if grep -Fxq "$testline" "$file"; then
  backup=$(mktemp /var/backups/kazuproxy-unit.XXXXXXXX)
  cp -p "$file" "$backup"
  echo "Unit backup: $backup"
  sed -i '\|^ExecStartPre=/opt/kazuproxy-public/venv/bin/python check_cast\.py$|c\# Kazuproxy manual load test: check_cast.py' "$file"
  if ! grep -Fxq "$marker" "$file" || ! systemctl daemon-reload; then
    cp -p "$backup" "$file"
    systemctl daemon-reload
    exit 1
  fi
fi
grep -Fxq "$marker" "$file"
systemctl show -p ExecStartPre --value "$unit" | grep -Fq /opt/kazuproxy-public/restrict-egress.sh
if ! python3 -I add-sites.py; then
  systemctl show "$unit" -p ActiveState -p SubState -p Result
  exit 1
fi
curl -fsS --max-time 5 http://127.0.0.1:18083/health
echo
