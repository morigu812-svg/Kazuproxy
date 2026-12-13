#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
dir=/opt/kazuproxy-public
unit=kazuproxy-public.service
backup=$(sudo mktemp -d /var/backups/kazu-timeouts.XXXXXXXX)
sudo cp -p "$dir"/{screencast,screencast_api}.py "$backup/"
echo "Backup $backup"
ready(){
 for i in {1..40}; do
   if curl -fs --max-time 2 http://127.0.0.1:18083/health | grep -q cdp-screencast; then return 0; fi
   sleep 1
 done
 return 1
}
if ! sudo install -m 644 public_reader.py screencast.py screencast_api.py "$dir/" || ! sudo systemctl restart "$unit" || ! ready; then
 sudo cp -p "$backup"/{screencast,screencast_api}.py "$dir/"
 sudo systemctl restart "$unit"
 echo "Restored previous version"
 exit 1
fi
echo "API READY"
sudo python3 -I - <<'PY'
from pathlib import Path
import http.client, json, time
pw=next(x.partition('=')[2] for x in Path('/etc/kazuproxy-public.env').read_text().splitlines() if x.startswith('BROWSER_PASSWORD='))
headers={'Origin':'https://kazuproxy.onrender.com','X-Browser-Request':'1','Content-Type':'application/json'}
def call(name, body):
    c=http.client.HTTPConnection('127.0.0.1',18083,timeout=38)
    start=time.monotonic()
    try:
        c.request('POST','/api/'+name,json.dumps(body),headers)
        r=c.getresponse()
        data=json.loads(r.read())
        print(name,r.status,round(time.monotonic()-start,2),'s',flush=True)
        if r.status!=200:
            if r.status==504: print(data.get('error'))
            raise SystemExit('Check failed: '+name)
        return data
    finally:
        c.close()
headers['Authorization']='Bearer '+call('login',{'password':pw})['session']
try:
    for site in ['example.org','ja.wikipedia.org']:
        print(site,flush=True)
        info=call('action',{'action':'navigate','url':'https://'+site+'/'})
        after=0
        for _ in range(4):
            frame=call('frame',{'stream':info['stream'],'after':after})
            if frame.get('image') and frame.get('url')==info['url']:
                break
            after=frame.get('seq',after)
        else:
            raise SystemExit('No frame')
finally:
    call('logout',{})
print('CHECK OK')
PY
