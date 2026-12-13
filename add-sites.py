"""Extend the deployed site's exact host list. Never print credentials."""
import os, subprocess, tempfile, time, json, http.client
from pathlib import Path

SITES = ("ja.wikipedia.org","en.wikipedia.org","upload.wikimedia.org",
         "developer.mozilla.org","docs.python.org","www.python.org",
         "www.w3.org","www.iana.org")
unit = "kazuproxy-public.service"

def extend(data):
    lines = data.splitlines(keepends=True)
    keys = [i for i,line in enumerate(lines) if line.startswith("APPROVED_HOSTS=")]
    if len(keys) != 1:
        raise ValueError("Expected one APPROVED_HOSTS line")
    i = keys[0]
    old = lines[i].partition("=")[2].strip()
    if any(c not in "abcdefghijklmnopqrstuvwxyz0123456789.-, " for c in old.lower()):
        raise ValueError("Unexpected host list format")
    hosts = dict.fromkeys(h.strip().lower() for h in old.split(",") if h.strip())
    hosts.update(dict.fromkeys(SITES))
    lines[i] = "APPROVED_HOSTS=" + ",".join(hosts) + "\n"
    return "".join(lines)

def write(path, data):
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False) as f:
        f.write(data)
    os.replace(f.name, path)

def restart():
    subprocess.run(["systemctl","restart",unit],check=True)
    for _ in range(60):
        conn = http.client.HTTPConnection("127.0.0.1",18083,timeout=2)
        try:
            conn.request("GET","/health")
            if json.loads(conn.getresponse().read()).get("mode")=="cdp-screencast":
                return
        except (OSError, http.client.HTTPException, ValueError):
            pass
        finally:
            conn.close()
        time.sleep(1)
    raise RuntimeError("API health check failed")

if __name__ == "__main__":
    path = Path("/etc/kazuproxy-public.env")
    original = path.read_text()
    updated = extend(original)
    if updated != original:
        print("Applying sites...",flush=True)
        write(path,updated)
        try:
            restart()
        except BaseException:
            write(path,original)
            print("Restored previous settings")
            restart()
            raise
    else:
        restart()
    print("SITES OK", ", ".join(SITES))
