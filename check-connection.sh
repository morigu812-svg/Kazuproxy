#!/usr/bin/env bash
# Run from the Oracle VM. Do not print cookies, tokens, env files or page contents.
set -eu
cd "$(dirname "$0")"
host=linkbase-osaka.81e1ce4d.nip.io
site=https://kazuproxy.onrender.com
unit=kazuproxy-public.service
echo '=== Kazuproxy connection ==='
date -u
printf 'DNS IPv4: '
getent ahostsv4 "$host" | awk '!seen[$1]++ {print $1}' || true
echo 'Expected: 129.225.206.77'
for svc in nginx "$unit"; do
  printf '%s: ' "$svc"
  systemctl is-active "$svc" || true
done
sudo nginx -t || exit 1
if ! systemctl is-active --quiet nginx; then sudo systemctl start nginx; fi
if ! systemctl is-active --quiet "$unit"; then
  sudo systemctl start "$unit" || { echo 'API start failed'; exit 1; }
fi
ss -ltnH '( sport = :443 or sport = :18083 )' | awk '{print "Listening:",$4}'
for i in {1..15}; do
  if curl -fs --max-time 2 http://127.0.0.1:18083/health >/dev/null; then break; fi
  sleep 1
done
echo 'Certificate served by nginx:'
timeout 6 openssl s_client -connect 127.0.0.1:443 -servername "$host" </dev/null 2>/dev/null | openssl x509 -noout -dates -checkhost "$host" || true
echo 'Local checks:'
if ! python3 - <<'PY'
import runpy
conf=runpy.run_path('connect-https.py')
conf['verify'](False)
conf['verify'](True)
PY
then
  echo 'Local check failed. Checking existing HTTPS route setup.'
  python3 connect-https.py || exit 1
fi
probe(){
  printf '%s: ' "$1"
  curl -sS --max-time 12 -o /dev/null -w 'HTTP %{http_code} %{content_type} (%{time_total}s)\n' \
    -H "Origin: $site" -H 'X-Browser-Request: 1' -H 'Content-Type: application/json' \
    -d '{}' "$2/api/session" || true
}
echo 'Expected HTTP 401 JSON without login'
probe 'Oracle public hostname from VM' "https://$host"
probe 'Render rewrite from VM' "$site"
echo '=== Done ==='
