#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
sudo grep -qx KAZUPROXY_GUEST=1 /etc/kazuproxy-public.env || { echo "Guest mode missing"; exit 1; }
dir=/opt/kazuproxy-public
unit=kazuproxy-public.service
backup=$(sudo mktemp -d /var/backups/kazu-warm.XXXXXXXX)
sudo cp -p "$dir"/{screencast,screencast_api}.py "$backup/"
echo "Backup $backup"
rollback(){
  sudo cp -p "$backup"/{screencast,screencast_api}.py "$dir/"
  sudo systemctl restart "$unit"
  echo "Restored previous API"
}
trap rollback ERR
sudo install -m 644 public_reader.py screencast.py screencast_api.py "$dir/"
sudo systemctl restart "$unit"
curl -fs --retry-connrefused --retry 30 --retry-delay 1 --max-time 3 http://127.0.0.1:18083/health
echo
sudo systemctl enable "$unit"
for i in {1..75}; do
  if curl -fs --max-time 2 http://127.0.0.1:18083/ready | grep -q '"chromium": true'; then
    trap - ERR
    echo "CHROMIUM ALWAYS ON"
    python3 check-guest.py
    exit 0
  fi
  sleep 1
done
echo "Chromium startup failed"
rollback
exit 1
