"""Run on the Oracle host as ubuntu. Only nginx file operations use sudo."""
import re, socket, subprocess, time
from pathlib import Path

host = "linkbase-osaka.81e1ce4d.nip.io"
origin = "https://kazuproxy.onrender.com"
actions = "login session frame action logout".split()

def run(*args, data=None):
    return subprocess.run(args, input=data, stdout=subprocess.PIPE, check=True, text=True).stdout

def select(dump):
    found = []
    for section in dump.split("# configuration file ")[1:]:
        name, _, body = section.partition(":\n")
        if re.search(r"(?m)^\s*server_name\s+" + re.escape(host) + r"\s*;", body):
            found.append(name)
    if len(found) != 1 or not found[0].startswith("/etc/nginx/"):
        raise RuntimeError("Expected one nginx file for " + host)
    return Path(found[0]).resolve()

def edit(body):
    marker = "# Kazuproxy HTTPS v1"
    if marker in body:
        return body
    matches = list(re.finditer(r"(?m)^[ \t]*server_name\s+" + re.escape(host) + r"\s*;", body))
    if len(matches) != 1:
        raise RuntimeError("Ambiguous server name")
    pos = matches[0].end()
    before = re.split(r"(?m)^\s*server\s*\{",body[:pos])[-1]
    if not re.search(r"listen\s+443\s+ssl\s*;",before):
        raise RuntimeError("Expected HTTPS server")
    routes = "\n    " + marker + "\n"
    for action in actions:
        routes += """
    location = /api/%s {
        if ($request_method !~ ^(POST|OPTIONS)$) { return 405; }
        client_max_body_size 8k;
        client_body_timeout 10s;
        proxy_connect_timeout 3s;
        proxy_read_timeout 40s;
        proxy_pass http://127.0.0.1:18083;
        proxy_set_header Cookie "";
        proxy_set_header Host $host;
        proxy_cache off;
        access_log off;
    }
""" % action
    return body[:pos]+routes+body[pos:]

def verify():
    for action in actions:
        result = run("curl","--noproxy","*","-sS","--max-time","8","-D","-","-o","/dev/null",
                     "--resolve",host+":443:127.0.0.1","-X","OPTIONS","-H","Origin: "+origin,
                     "-H","Access-Control-Request-Method: POST",
                     "-H","Access-Control-Request-Headers: authorization,content-type,x-browser-request",
                     "https://"+host+"/api/"+action)
        if result.split()[1] != "204" or "access-control-allow-origin: "+origin not in result.lower():
            raise RuntimeError("HTTPS preflight failed: "+action)

def main():
    if socket.gethostbyname(host) != "129.225.206.77":
        raise RuntimeError("DNS mismatch")
    run("curl","-fsS","--max-time","5","http://127.0.0.1:18083/health")
    path = select(run("sudo","nginx","-T"))
    original = run("sudo","cat",str(path))
    updated = edit(original)
    if original != updated:
        backup = "/var/backups/kazuproxy-nginx-"+str(time.time_ns())
        run("sudo","cp","-p",str(path),backup)
        print("Backup",backup)
        try:
            run("sudo","tee",str(path),data=updated)
            run("sudo","nginx","-t")
            run("sudo","systemctl","reload","nginx")
            time.sleep(1)
            verify()
        except BaseException:
            run("sudo","cp","-p",backup,str(path))
            run("sudo","nginx","-t")
            run("sudo","systemctl","reload","nginx")
            print("Restored nginx")
            raise
    else:
        verify()
    print("HTTPS OK - 5 routes")
if __name__ == "__main__":
    main()
