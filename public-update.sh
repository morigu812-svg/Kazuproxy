#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
unit=kazuproxy-public.service
dir=/opt/kazuproxy-public
envfile=/etc/kazuproxy-public.env
test "$(systemctl show "$unit" -p User --value)" = kazucdp
systemctl show "$unit" -p ExecStartPre --value | grep -Fq /opt/kazuproxy-public/restrict-egress.sh
sudo grep -qx KAZUPROXY_GUEST=1 "$envfile"
backup=$(sudo mktemp -d /var/backups/kazu-reader.XXXXXXXX)
sudo cp -p "$envfile" "$dir"/{screencast,screencast_api}.py "$backup/"
if sudo test -f "$dir/public_reader.py"; then sudo cp -p "$dir/public_reader.py" "$backup/"; fi
echo "Backup $backup"
rollback(){
  trap - ERR
  sudo cp -p "$backup/kazuproxy-public.env" "$envfile"
  sudo cp -p "$backup"/{screencast,screencast_api}.py "$dir/"
  if sudo test -f "$backup/public_reader.py"; then sudo cp -p "$backup/public_reader.py" "$dir/"; fi
  sudo systemctl restart "$unit"
  echo "Restored previous API"
}
trap rollback ERR
sudo install -m 644 screencast.py screencast_api.py public_reader.py "$dir/"
sudo sed -i '/^KAZUPROXY_PUBLIC_READER=/d' "$envfile"
echo KAZUPROXY_PUBLIC_READER=1 | sudo tee -a "$envfile" >/dev/null
sudo install -m 644 check-interactive.py "$dir/"
exe=$(sudo sed -n 's/^CHROMIUM_EXECUTABLE=//p' "$envfile")
sudo systemctl stop "$unit"
sudo -u kazucdp env CHROMIUM_EXECUTABLE="$exe" "$dir/venv/bin/python" "$dir/check-interactive.py"
sudo systemctl start "$unit"
for i in {1..75}; do
  if curl -fs --max-time 2 http://127.0.0.1:18083/ready | grep -q '"chromium": true'; then
    sudo iptables -C OUTPUT -m owner --uid-owner kazucdp -j KAZU_CDP
    sudo ip6tables -C OUTPUT -m owner --uid-owner kazucdp -j KAZU_CDP
    python3 check-guest.py --public
    trap - ERR
    echo 'INTERACTIVE READER OK'
    exit 0
  fi
  sleep 1
done
rollback
exit 1
