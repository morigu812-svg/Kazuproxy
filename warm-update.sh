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
sudo install -m 644 screencast.py screencast_api.py "$dir/"
sudo systemctl restart "$unit"
curl -fs --retry-connrefused --retry 30 --retry-delay 1 --max-time 3 http://127.0.0.1:18083/health
echo
trap - ERR
echo "First request"
python3 check-guest.py
echo "Second request"
python3 check-guest.py
