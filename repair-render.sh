#!/bin/bash
# Route only the two source ranges already permitted on this VM for Render.
set -euo pipefail
cd "$(dirname "$0")"
host=linkbase-osaka.81e1ce4d.nip.io
origin=https://kazuproxy.onrender.com
file=/etc/nginx/conf.d/zz-kazuproxy-render.conf
unit=kazuproxy-render-route.service
helper=/usr/local/sbin/kazuproxy-render-route
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
probe(){
  local code
  code=$(curl -sS --max-time 12 -o "$tmp/body" -w '%{http_code}' -H "Origin: $origin" -H 'Content-Type: application/json' -H 'X-Browser-Request: 1' -d '{}' "$@" ) || return 1
  echo "HTTP $code"
  [[ $code = 401 ]] && python3 -c 'import json,sys;sys.exit(not isinstance(json.load(open(sys.argv[1])).get("error"),str))' "$tmp/body"
}
echo 'Render before'
if probe "$origin/api/session"; then echo 'Render already reachable'; exit 0; fi
sudo nginx -t
for p in "$file" "$helper" "/etc/systemd/system/$unit"; do
  if sudo test -e "$p"; then echo "Already installed: $p"; exit 1; fi
done
if [[ -n $(ss -H -ltn 'sport = :18443') ]]; then echo '18443 already used'; exit 1; fi
for net in 74.220.52.0/24 74.220.60.0/24; do
  sudo iptables -w 5 -C INPUT -s "$net" -p tcp --dport 8443 -m comment --comment kazupc-render-8443 -j ACCEPT || { echo 'Source rule changed'; exit 1; }
done
cat > "$tmp/site" <<NGINX
server {
    listen 18443 ssl default_server;
    server_name _;
    ssl_certificate /etc/letsencrypt/live/$host/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/$host/privkey.pem;
    if (\$host != $host) { return 404; }
    location / { return 404; }
NGINX
python3 - >> "$tmp/site" <<'PY'
import runpy
c=runpy.run_path('connect-https.py')
s=c['edit']('server {\n listen 443 ssl;\n server_name '+c['host']+';\n}')
paths=s[s.index('# Kazuproxy HTTPS'):]
assert paths.count('location = /api/')==5
print(paths)
PY
cat > "$tmp/route" <<'ROUTE'
#!/bin/bash
set -eu
for src in 74.220.52.0/24 74.220.60.0/24; do
  nat=(-i ens3 -p tcp -s "$src" -d 10.0.0.153 --dport 443 -m comment --comment kazuproxy-only -j REDIRECT --to-ports 18443)
  allow=(-i ens3 -p tcp -s "$src" -d 10.0.0.153 --dport 18443 -m conntrack --ctstate DNAT --ctorigdstport 443 -m comment --comment kazuproxy-only -j ACCEPT)
  fw(){ iptables -w 5 "$@"; }
  if [[ $1 == start ]]; then
    fw -C INPUT "${allow[@]}" 2>/dev/null || fw -I INPUT 1 "${allow[@]}"
    fw -t nat -C PREROUTING "${nat[@]}" 2>/dev/null || fw -t nat -I PREROUTING 1 "${nat[@]}"
  else
    fw -t nat -D PREROUTING "${nat[@]}" 2>/dev/null || true
    fw -D INPUT "${allow[@]}" 2>/dev/null || true
  fi
done
ROUTE
ip -4 addr show dev ens3 | grep -q 'inet 10\.0\.0\.153/' || { echo 'VM address changed'; exit 1; }
cat > "$tmp/unit" <<UNIT
[Unit]
Description=Kazuproxy isolated Render listener
After=nginx.service network-online.target netfilter-persistent.service
Requires=nginx.service
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=$helper start
ExecStop=$helper stop
[Install]
WantedBy=multi-user.target
UNIT
rollback(){
  trap - ERR INT TERM
  set +e
  sudo systemctl disable --now "$unit" 2>/dev/null
  if sudo test -x "$helper"; then sudo "$helper" stop; fi
  sudo rm -f "$file" "$helper" "/etc/systemd/system/$unit"
  sudo systemctl daemon-reload
  sudo nginx -t && sudo systemctl reload nginx
  echo 'Rollback completed. Check messages above.'
  exit 1
}
trap rollback ERR INT TERM
sudo install -m 644 "$tmp/site" "$file"
sudo nginx -t
sudo systemctl reload nginx
sleep 1
echo 'Local isolated API'
probe --resolve "$host:18443:127.0.0.1" "https://$host:18443/api/session" || rollback
sudo install -m 755 "$tmp/route" "$helper"
sudo install -m 644 "$tmp/unit" "/etc/systemd/system/$unit"
sudo systemctl daemon-reload
sudo systemctl start "$unit"
echo 'Render after'
for i in 1 2 3; do
  if probe "$origin/api/session"; then
    sudo systemctl enable "$unit"
    trap - ERR INT TERM
    echo 'RENDER API OK (401 expected without login)'
    exit 0
  fi
  sleep 1
done
sudo iptables -t nat -nvL PREROUTING | grep kazuproxy-only || true
rollback
