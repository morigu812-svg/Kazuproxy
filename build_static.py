"""Generate only public static assets. The API URL is public, not a credential."""
import json
import os
import shutil
from pathlib import Path
from static_api import https_origin

def build():
    root = Path(__file__).resolve().parent
    output = root / "public"
    api = os.environ.get("KAZUPROXY_API_URL", "").strip().rstrip("/")
    if api:
        api = https_origin(api)
    fallback = ("https://linkbase-osaka.81e1ce4d.nip.io"
                if api == "https://kazuproxy.onrender.com" else "")
    if output.exists():
        shutil.rmtree(output)
    output.mkdir()
    policy = ("default-src 'none'; script-src 'self'; style-src 'self'; "
              "img-src 'self' data:; manifest-src 'self'; media-src https:; base-uri 'none'; form-action 'none'; connect-src 'self' "
              + ((api + " " + fallback).strip() if api else "'none'"))
    html = (root / "static" / "index.html").read_text(encoding="utf-8")
    html = html.replace("<!-- KAZUPROXY_CSP -->",
        '<meta http-equiv="Content-Security-Policy" content="' + policy + '">')
    import hashlib
    version = hashlib.sha256((root / "static/app.js").read_bytes() + api.encode()).hexdigest()[:12]
    for name in ("app.js", "config.js"):
        html = html.replace('src="/'+name+'"', 'src="/'+name+'?v='+version+'"')
    (output / "index.html").write_text(html, encoding="utf-8")
    for name in ("app.js", "style.css", "compass.svg", "apple-touch-icon.png",
                 "icon-32.png", "icon-192.png", "icon-512.png", "site.webmanifest"):
        shutil.copyfile(root / "static" / name, output / name)
    (output / "config.js").write_text("window.KAZUPROXY_API_URL = " + json.dumps(api) + ";\n"
        + "window.KAZUPROXY_FALLBACK_URL = " + json.dumps(fallback) + ";\n", encoding="utf-8")
    print("Static build complete." if api else "Static build complete (Oracle URL not configured).")

if __name__ == "__main__":
    build()
