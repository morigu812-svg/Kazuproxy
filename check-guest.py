"""Check Kazuproxy without printing tokens, passwords or page data."""
import http.client
import json
import runpy
import socket
import subprocess
import time
from pathlib import Path

root = Path(__file__).resolve().parent
config = runpy.run_path(str(root / 'connect-https.py'))
host = config['host']
origin = config['origin']
unit = 'kazuproxy-public.service'
headers = {'Origin':origin,'X-Browser-Request':'1','Content-Type':'application/json'}

class LocalTLS(http.client.HTTPSConnection):
    def connect(self):
        s = socket.create_connection(('127.0.0.1',443),timeout=self.timeout)
        self.sock = self._context.wrap_socket(s, server_hostname=host)

def call(action, body):
    print(action, end=' ',flush=True)
    start = time.monotonic()
    c = LocalTLS(host,timeout=36)
    try:
        c.request('POST','/api/'+action,json.dumps(body),headers)
        r = c.getresponse()
        raw = r.read()
        print('HTTP',r.status,round(time.monotonic()-start,2),'s',flush=True)
        if r.getheader('Access-Control-Allow-Origin') != origin:
            raise RuntimeError('CORS missing or duplicate')
        if r.status != 200:
            if r.status==504 and r.getheader('Content-Type','').startswith('application/json'):
                print(json.loads(raw).get('error','Timeout')[:80])
            raise RuntimeError(action+' failed')
        return json.loads(raw)
    finally:
        c.close()

def check():
    config['verify'](False)
    config['verify'](True)
    import sys
    url='https://example.com/' if '--public' in sys.argv else 'https://example.org/'
    guest=call('login',{'url':url})
    headers['Authorization']='Bearer '+guest['session']
    try:
        result=call('action',{'action':'navigate','url':url})
        print("Timing ms:",result.get("timing_ms","not installed"))
        frame=call('frame',{'stream':result['stream'],'after':0})
        if not frame.get('image'):
            raise RuntimeError('No JPEG')
    finally:
        call('logout',{})
        headers.pop('Authorization',None)
    print('GUEST HTTPS + JPEG OK')

if __name__=='__main__':
    enabled=subprocess.run(['sudo','grep','-qx','KAZUPROXY_GUEST=1','/etc/kazuproxy-public.env'])
    if enabled.returncode==1:
        print('Installing guest mode',flush=True)
        subprocess.run(['bash',str(root/'enable-guest.sh')],check=True)
    else:
        enabled.check_returncode()
    if subprocess.run(['systemctl','is-active','--quiet',unit]).returncode:
        subprocess.run(['sudo','systemctl','start',unit],check=True)
        time.sleep(3)
    try:
        check()
    except (OSError,RuntimeError,subprocess.CalledProcessError) as e:
        print('FAILED:',e,flush=True)
        subprocess.run(['systemctl','show',unit,'-p','ActiveState','-p','SubState','-p','Result'])
        raise SystemExit(1)
