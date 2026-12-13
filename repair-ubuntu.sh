#!/usr/bin/env bash
set -Eeu -o pipefail
trap 'rc=$?; echo "FAILED: $0 line $LINENO (exit $rc)" >&2' ERR
cd "$(dirname "$0")"
source /etc/os-release
[[ "$ID" == ubuntu && "$VERSION_ID" == 24.04 && $EUID != 0 ]] || exit 1
[[ $(cat /proc/sys/kernel/apparmor_restrict_unprivileged_userns) == 1 ]] || {
  echo "AppArmor user namespace restriction not detected"; exit 1; }
root="$HOME/.local/share/kazuproxy-cdp"
source "$root/venv/bin/activate"
# Obtain a fresh copy in a private directory. Never grant userns on a writable path.
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
PLAYWRIGHT_BROWSERS_PATH="$tmp" python -m playwright install chromium --only-shell
mapfile -d '' -t matches < <(find "$tmp" -type f -name chrome-headless-shell -executable -print0)
if (( ${#matches[@]} != 1 )); then
  echo "Expected one executable chrome-headless-shell, found ${#matches[@]}" >&2
  find "$tmp" -maxdepth 3 -type d >&2
  exit 1
fi
shell_dir=$(dirname "${matches[0]}")
echo "Chromium found: $shell_dir"
profile=/etc/apparmor.d/kazuproxy-cdp
if [[ -e "$profile" ]] && ! sudo grep -qx '# Managed by Kazuproxy' "$profile"; then
  echo "Existing profile: $profile"; exit 1
fi
bin=$(sudo mktemp -d /opt/kazuproxy-cdp.XXXXXXXX)
sudo cp -R --no-preserve=ownership,mode "$shell_dir/." "$bin/"
sudo chmod -R u=rwX,go=rX "$bin"
export CHROMIUM_EXECUTABLE="$bin/chrome-headless-shell"
cat <<PROFILE | sudo tee "$profile" >/dev/null
# Managed by Kazuproxy
abi <abi/4.0>,
include <tunables/global>
profile kazuproxy-cdp $CHROMIUM_EXECUTABLE flags=(unconfined) {
  userns,
}
PROFILE
sudo apparmor_parser -r "$profile"
echo "AppArmor profile loaded"
bash setup-oracle.sh
curl -fsS -X OPTIONS -D - -o /dev/null http://127.0.0.1:18083/api/login \
  -H 'Origin: https://kazuproxy.onrender.com' \
  -H 'Access-Control-Request-Method: POST' \
  -H 'Access-Control-Request-Headers: content-type,x-browser-request,authorization' |
  grep -i '^access-control-allow-origin: https://kazuproxy.onrender.com'
echo "Local CORS OK"
for service in nginx caddy apache2; do
  if systemctl is-active --quiet "$service"; then echo "$service active"; fi
done
ss -ltn '( sport = :443 or sport = :80 )'
