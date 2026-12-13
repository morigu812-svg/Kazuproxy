"""Read-only diagnosis. Only read aggregate firewall counters, never packet data."""
import subprocess,time

def counters():
    lines=subprocess.check_output(['sudo','-n','iptables','-w','5','-nvxL','INPUT'],text=True)
    hits,reject=0,0
    for line in lines.splitlines():
        parts=line.split()
        if len(parts)<3 or not parts[0].isdigit(): continue
        if parts[2]=='LINKBASE_GAS_HTTPS': hits+=int(parts[0])
        if parts[2]=='REJECT': reject+=int(parts[0])
    return hits,reject

def probe():
    p=subprocess.run(['curl','-sS','--max-time','8','-H','Origin: https://kazuproxy.onrender.com',
        '-H','Content-Type: application/json','-H','X-Browser-Request: 1','-d','{}',
        '-o','/dev/null','-w','%{http_code}','https://kazuproxy.onrender.com/api/session'],
        text=True,capture_output=True)
    return p.stdout if not p.returncode else 'curl-error'

def main():
    print('Expected 401 without login. No settings changed.')
    print('test      HTTP   new443   INPUT-reject')
    for n in range(8):
        before=counters()
        start=time.monotonic()
        code=probe() if n%2 else '-'
        time.sleep(max(.25,2-(time.monotonic()-start)))
        after=counters()
        print('%-9s %-6s %5d %9d'%('Render' if n%2 else 'idle',code,after[0]-before[0],after[1]-before[1]),flush=True)
    print('Done')
if __name__=='__main__':
    try: main()
    except subprocess.CalledProcessError: raise SystemExit('Cannot read INPUT counters. No settings changed.')
