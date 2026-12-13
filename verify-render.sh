#!/bin/bash
# Verify individual Render sources using a temporary challenge on an isolated listener.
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
# Count only new HTTPS attempts reaching the final rejection rule.
idx=$(sudo iptables -w 5 -nL INPUT --line-numbers | awk '$2=="REJECT"{print $1; exit}')
[[ $idx =~ ^[0-9]+$ ]] || { echo 'INPUT rules changed'; exit 1; }
name=kzproof$$
watch=(-i ens3 -d 10.0.0.153 -p tcp --dport 443 --syn -m conntrack --ctstate NEW -m recent --name "$name" --set)
unwatch(){ sudo iptables -w 5 -D INPUT "${watch[@]}"; }
sudo iptables -w 5 -I INPUT "$idx" "${watch[@]}"
trap 'unwatch; exit 1' ERR INT TERM
echo 'Checking rejected connections'
for n in {1..10}; do
  curl -sS --max-time 5 -o /dev/null -H "Origin: $origin" -H 'Content-Type: application/json' -H 'X-Browser-Request: 1' -d '{}' "$origin/api/session" || true
done
sudo cat "/proc/net/xt_recent/$name" > "$tmp/seen"
unwatch
trap - ERR INT TERM
python3 - "$tmp/seen" > "$tmp/candidates" <<'PY'
import ipaddress,sys,re
for ip in sorted(set(re.findall(r'\bsrc=([0-9.]+)',open(sys.argv[1]).read()))):
    addr=ipaddress.IPv4Address(ip)
    if addr.is_global and not addr.is_multicast: print(addr)
PY
count=$(wc -l < "$tmp/candidates")
echo "Candidates: $count"
((count>0 && count<=16)) || exit 1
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
make_route(){
cat > "$tmp/route" <<'ROUTE'
#!/bin/bash
set -eu
for src in SOURCES; do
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
sed -i "s/SOURCES/$(paste -sd' ' "$1")/" "$tmp/route"
}
make_route "$tmp/candidates"
nonce=$(python3 -c 'import secrets;print(secrets.token_hex(20))')
python3 - "$tmp/site" "$nonce" > "$tmp/proof" <<'PYCODE'
import sys
body=open(sys.argv[1]).read()
key="location = /api/session {"
assert body.count(key)==1
print(body.split("# Kazuproxy HTTPS")[0]+key+'\n        if ($arg_kzproof = '+sys.argv[2]+') { return 200 "$remote_addr"; } return 404; } }')
PYCODE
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
wait_local(){
  local phase=$1 attempt code
  local args=(--noproxy '*' --resolve "$host:18443:127.0.0.1" --connect-timeout 1 --max-time 3 -sS -o "$tmp/local" -w '%{http_code}')
  for attempt in {1..30}; do
    if [[ $phase == proof ]]; then
      if code=$(curl "${args[@]}" "https://$host:18443/api/session?kzproof=$nonce" 2>"$tmp/error") &&
         [[ $code == 200 && $(cat "$tmp/local") == 127.0.0.1 ]]; then
        echo "Local challenge OK (attempt $attempt)"
        return 0
      fi
    else
      if code=$(curl "${args[@]}" -H "Origin: $origin" -H 'Content-Type: application/json' -H 'X-Browser-Request: 1' -d '{}' "https://$host:18443/api/session" 2>"$tmp/error") &&
         [[ $code == 401 ]] && python3 -c 'import json,sys;sys.exit(not isinstance(json.load(open(sys.argv[1])).get("error"),str))' "$tmp/local"; then
        echo "Local API HTTP 401 OK (attempt $attempt)"
        return 0
      fi
    fi
    sleep 1
  done
  echo "Local $phase failed: HTTP $code"
  cat "$tmp/error"
  ss -H -ltn 'sport = :18443'
  sudo systemctl is-active nginx || true
  sudo tail -n 100 /var/log/nginx/error.log | grep -E 'emerg|alert|bind\(' | grep -v 'request:' | tail -4 || true
  return 1
}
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
sudo install -m 644 "$tmp/proof" "$file"
if ! sudo nginx -T 2>"$tmp/nginx-test" | grep -F "# configuration file $file:" >/dev/null; then
  cat "$tmp/nginx-test"
  echo "nginx did not load $file"
  rollback
fi
sudo nginx -t
sudo systemctl reload nginx
echo 'Waiting for local challenge'
wait_local proof || rollback
sudo install -m 755 "$tmp/route" "$helper"
sudo install -m 644 "$tmp/unit" "/etc/systemd/system/$unit"
sudo systemctl daemon-reload
sudo systemctl start "$unit"
echo 'Verifying through Render'
for n in {1..20}; do
  if curl -fs --max-time 6 -H "Origin: $origin" -H 'Content-Type: application/json' -H 'X-Browser-Request: 1' -d '{}' "$origin/api/session?kzproof=$nonce" > "$tmp/answer"; then
    ip=$(cat "$tmp/answer")
    if grep -Fxq -- "$ip" "$tmp/candidates"; then
      echo "$ip" >> "$tmp/verified"
    fi
  fi
  if [[ -s $tmp/verified ]] && [[ $(sort -u "$tmp/verified" | wc -l) -eq $count ]]; then break; fi
done
if [[ ! -s $tmp/verified ]]; then echo 'No verified Render source'; rollback; fi
sort -u "$tmp/verified" > "$tmp/confirmed"
echo "Verified addresses: $(wc -l < "$tmp/confirmed")"
sudo systemctl stop "$unit"
make_route "$tmp/confirmed"
sudo install -m 755 "$tmp/route" "$helper"
sudo install -m 644 "$tmp/site" "$file"
sudo nginx -t
sudo systemctl reload nginx
wait_local api || rollback
sudo systemctl start "$unit"
echo 'Render after' 
for n in 1 2 3; do
  probe "$origin/api/session" || rollback
done
sudo systemctl enable "$unit"
trap - ERR INT TERM
echo 'RENDER API OK (401 expected without login)'
