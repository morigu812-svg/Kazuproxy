#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
unit=kazuproxy-public.service
dir=/opt/kazuproxy-public
envfile=/etc/kazuproxy-public.env
backup=$(sudo mktemp -d /var/backups/kazu-guest.XXXXXXXX)
sudo cp -p "$envfile" "$dir/screencast_api.py" "$dir/screencast.py" "$backup/"
echo "Backup $backup"
rollback(){
 sudo cp -p "$backup/kazuproxy-public.env" "$envfile"
 sudo cp -p "$backup/screencast_api.py" "$backup/screencast.py" "$dir/"
 sudo systemctl restart "$unit"
 echo 'Restored previous settings'
}
trap rollback ERR
sudo install -m 644 public_reader.py screencast.py screencast_api.py "$dir/"
sudo sed -i '/^KAZUPROXY_GUEST=/d' "$envfile"
echo KAZUPROXY_GUEST=1 | sudo tee -a "$envfile" >/dev/null
sudo systemctl restart "$unit"
python3 -I - <<'PY'
import time, json, http.client
headers={"Origin":"https://kazuproxy.onrender.com","X-Browser-Request":"1","Content-Type":"application/json"}
def call(path,body):
    c=http.client.HTTPConnection("127.0.0.1",18083,timeout=10)
    try:
        c.request("POST","/api/"+path,json.dumps(body),headers)
        r=c.getresponse()
        if r.status!=200:
            raise RuntimeError("HTTP "+str(r.status))
        return json.loads(r.read())
    finally:
        c.close()
for i in range(40):
    try:
        guest=call("login",{"url":"https://example.org/"})
        break
    except ConnectionRefusedError:
        time.sleep(1)
else:
    raise SystemExit("Service unavailable")
headers["Authorization"]="Bearer "+guest["session"]
call("logout",{})
print("GUEST OK")
PY
trap - ERR
