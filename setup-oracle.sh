#!/usr/bin/env bash
# Run as a dedicated, unprivileged Linux account.
set -Eeu -o pipefail
trap 'rc=$?; echo "FAILED: $0 line $LINENO (exit $rc)" >&2' ERR
umask 077
cd "$(dirname "$0")"
if (( EUID == 0 )); then echo '一般ユーザーで実行してください。'; exit 1; fi
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,11) else "Python 3.11+ required")'
systemctl --user show-environment >/dev/null
unit=kazuproxy-cdp.service
if systemctl --user is-active --quiet "$unit"; then echo "Already running: $unit"; exit 1; fi
python3 - <<'PY'
import socket
with socket.socket() as s:
    s.bind(("127.0.0.1",18083))
PY
dest="$HOME/.local/share/kazuproxy-cdp"
mkdir -p "$dest" "$HOME/.config/systemd/user"
cp app.py static_api.py public_reader.py screencast.py screencast_api.py check_cast.py requirements-oracle.txt "$dest/"
cd "$dest"
python3 -m venv venv
source venv/bin/activate
python -m pip install -q -r requirements-oracle.txt
if [[ -z "${CHROMIUM_EXECUTABLE:-}" ]]; then
  python -m playwright install chromium --only-shell
else
  [[ -x "$CHROMIUM_EXECUTABLE" ]] || { echo "Chromium is not executable: $CHROMIUM_EXECUTABLE"; exit 1; }
fi
export MAX_SESSIONS=5
python check_cast.py
if [[ ! -e service.env ]]; then
  python - <<'PY'
import secrets
with open("service.env","x") as f:
    print("KAZUPROXY_STATIC_ORIGIN=https://kazuproxy.onrender.com", file=f)
    print("APPROVED_HOSTS=example.org", file=f)
    print("BROWSER_PASSWORD="+secrets.token_urlsafe(24), file=f)
    print("MAX_SESSIONS=5", file=f)
    print("PORT=18083", file=f)
PY
fi
sed -i "/^CHROMIUM_EXECUTABLE=/d" service.env
if [[ -n "${CHROMIUM_EXECUTABLE:-}" ]]; then
  printf "CHROMIUM_EXECUTABLE=%s\n" "$CHROMIUM_EXECUTABLE" >> service.env
fi
file="$HOME/.config/systemd/user/$unit"
if [[ -e "$file" ]] && ! grep -qx '# Managed by Kazuproxy' "$file"; then echo "Existing unit: $file"; exit 1; fi
cat > "$file" <<'UNIT'
# Managed by Kazuproxy
[Unit]
Description=Kazuproxy local CDP API
[Service]
WorkingDirectory=%h/.local/share/kazuproxy-cdp
EnvironmentFile=%h/.local/share/kazuproxy-cdp/service.env
ExecStart=%h/.local/share/kazuproxy-cdp/venv/bin/python screencast_api.py
Restart=on-failure
RestartSec=5
UMask=0077
[Install]
WantedBy=default.target
UNIT
systemctl --user daemon-reload
systemctl --user start "$unit"
python - <<'PY'
import json,time,urllib.request
for _ in range(30):
    try:
        with urllib.request.urlopen("http://127.0.0.1:18083/health",timeout=2) as r:
            if json.load(r)=={"ok":True,"mode":"cdp-screencast"}:
                break
    except OSError:
        pass
    time.sleep(.3)
else:
    raise SystemExit("Check journalctl --user -u kazuproxy-cdp.service")
PY
systemctl --user enable "$unit"
echo 'READY (local only) 127.0.0.1:18083'
