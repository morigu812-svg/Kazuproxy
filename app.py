#!/usr/bin/env python3
"""Kazuproxy preview. Render serves the UI; Oracle renders approved sites."""
import base64
import hmac
import http.server
import json
import os
import re
import secrets
import time
import threading
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

MODE = os.environ.get("BROWSER_MODE", "render")
TOKEN = os.environ.get("ORACLE_BROWSER_TOKEN", "")
PASSWORD = os.environ.get("BROWSER_PASSWORD", "")
ORIGIN = os.environ.get("ORACLE_BROWSER_URL", "").rstrip("/")
HOSTS = frozenset(s.strip().lower() for s in os.environ.get(
    "APPROVED_HOSTS", "example.org").split(",") if s.strip())
W, H = 1100, 700
LIMIT = 8192
MAX_RESPONSE = 2_000_000
MAX_SESSIONS = min(5, max(1, int(os.environ.get("MAX_SESSIONS", "5"))))
IDLE_SECONDS = 300
SESSION_SECONDS = 3600
SESSION = {}
SESSION_LOCK = threading.RLock()
AUTH_FAILURES = {}
ORACLE_SLOTS = threading.BoundedSemaphore(MAX_SESSIONS)
pool = None

def prune_sessions(now):
    # Caller holds SESSION_LOCK.
    for sid, (idle, absolute) in list(SESSION.items()):
        if min(idle, absolute) <= now:
            SESSION.pop(sid, None)

def lookup_session(sid, now, touch=True):
    with SESSION_LOCK:
        prune_sessions(now)
        if sid not in SESSION:
            return None
        idle, absolute = SESSION[sid]
        if touch:
            SESSION[sid] = (now + IDLE_SECONDS, absolute)
        return sid

def new_session(existing, now):
    with SESSION_LOCK:
        prune_sessions(now)
        if existing in SESSION:
            return lookup_session(existing, now)
        if len(SESSION) >= MAX_SESSIONS:
            return None
        sid = secrets.token_urlsafe(32)
        SESSION[sid] = (now + IDLE_SECONDS, now + SESSION_SECONDS)
        return sid

def approved_url(url):
    if not isinstance(url, str) or len(url) > 2048 or any(ord(c) <= 32 for c in url):
        return False
    try:
        u = urllib.parse.urlsplit(url)
        return (u.scheme == "https" and u.hostname in HOSTS
                and u.username is None and u.password is None
                and u.port in (None, 443) and "\\" not in u.netloc)
    except ValueError:
        return False

def compare(a, b):
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))

class Browser:
    def __init__(self, browser):
        self.context = browser.new_context(
            viewport={"width": W, "height": H}, device_scale_factor=1,
            service_workers="block", accept_downloads=False,
            java_script_enabled=False)
        try:
            def restrict(route):
                if approved_url(route.request.url) and route.request.method in ("GET", "HEAD"):
                    route.continue_()
                else:
                    route.abort()
            self.context.route("**/*", restrict)
            self.context.route_web_socket("**/*", lambda ws: ws.close())
            self.page = self.context.new_page()
            self.context.on("page", lambda p: p.close() if p != self.page else None)
            self.page.set_default_timeout(5000)
            self.page.set_default_navigation_timeout(12000)
            self.page.on("download", lambda d: d.cancel())
        except Exception:
            self.context.close()
            raise
        self.last = time.monotonic()

    def close(self):
        self.context.close()

    def perform(self, d):
        self.last = time.monotonic()
        action = d.get("action")
        p = self.page
        warning = ""
        if action == "navigate":
            url = d.get("url", "")
            if not approved_url(url):
                raise ValueError("許可リストに含まれるHTTPSサイトのみ閲覧できます。")
            p.goto(url, wait_until="domcontentloaded")
        elif action == "click":
            x, y = d.get("x"), d.get("y")
            if type(x) not in (int, float) or type(y) not in (int, float) or not (0 <= x < W and 0 <= y < H):
                raise ValueError("操作位置が不正です。")
            # Read-only preview: follow approved links, not submit forms.
            hit = p.evaluate("""([x,y]) => {
                const e=document.elementFromPoint(x,y);
                const a=e && e.closest('a[href]');
                return a && a.href;
            }""", [x, y])
            if hit and approved_url(hit):
                p.goto(hit, wait_until="domcontentloaded")
            elif hit:
                warning = "リンク先は閲覧許可の対象外です。"
        elif action == "back":
            p.go_back(wait_until="domcontentloaded")
        elif action == "forward":
            p.go_forward(wait_until="domcontentloaded")
        elif action == "reload":
            p.reload(wait_until="domcontentloaded")
        elif action == "scroll":
            delta = d.get("delta")
            if type(delta) not in (float, int) or not -1400 <= delta <= 1400:
                raise ValueError("スクロール量が不正です。")
            p.mouse.wheel(0, delta)
            p.wait_for_timeout(100)
        elif action != "snapshot":
            raise ValueError("未対応の操作です。")
        if p.url != "about:blank" and not approved_url(p.url):
            p.goto("about:blank")
            raise ValueError("許可外への移動を中止しました。")
        image = p.screenshot(type="jpeg", quality=78, timeout=8000)
        return {"url": p.url, "title": p.title()[:200], "image": base64.b64encode(image).decode("ascii"),
                "warning": warning}

class BrowserPool:
    """Single Chromium process, independent storage and page per session."""
    def __init__(self, factory=None):
        self.sessions = {}
        self.pw = None
        self.browser = None
        self.factory = factory

    def acquire(self, sid):
        self.prune(time.monotonic())
        if sid in self.sessions:
            return self.sessions[sid]
        if len(self.sessions) >= MAX_SESSIONS:
            raise ValueError("同時利用の上限に達しました。少し時間をおいて再試行してください。")
        if self.factory:
            context = self.factory()
        else:
            if self.browser is None:
                from playwright.sync_api import sync_playwright
                self.pw = sync_playwright().start()
                try:
                    self.browser = self.pw.chromium.launch(
                        headless=True, chromium_sandbox=True,
                        args=["--disable-background-networking", "--disable-quic",
                              "--disable-dev-shm-usage"])
                except Exception:
                    self.pw.stop()
                    self.pw = None
                    raise
            try:
                context = Browser(self.browser)
            except Exception:
                if not self.sessions:
                    self.shutdown_browser()
                raise
        self.sessions[sid] = context
        return context

    def release(self, sid):
        context = self.sessions.pop(sid, None)
        if context:
            try:
                context.close()
            finally:
                if not self.sessions:
                    self.shutdown_browser()

    def shutdown_browser(self):
        browser, pw = self.browser, self.pw
        self.browser = self.pw = None
        try:
            if browser:
                browser.close()
        finally:
            if pw:
                pw.stop()

    def prune(self, now):
        for sid, context in list(self.sessions.items()):
            if now - context.last >= IDLE_SECONDS:
                self.release(sid)

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def oracle_call(d):
    url = urllib.parse.urlsplit(ORIGIN)
    if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
        raise RuntimeError("Oracle HTTPS URL is not configured")
    req = urllib.request.Request(ORIGIN + "/action",
        data=json.dumps(d).encode(), method="POST",
        headers={"Content-Type": "application/json", "Authorization": "Bearer " + TOKEN})
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=100) as r:
            data = r.read(MAX_RESPONSE + 1)
            if len(data) > MAX_RESPONSE:
                raise RuntimeError("response exceeds limit")
            return json.loads(data)
    except urllib.error.HTTPError as e:
        if e.code == 400:
            return json.loads(e.read(LIMIT))
        raise RuntimeError("Oracle connection failed") from e

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, status, data, kind="application/json; charset=utf-8", cookie=None):
        body = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
                         "default-src 'none'; script-src 'self'; style-src 'self'; img-src data:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        n = int(self.headers.get("Content-Length", "0"))
        if not 0 < n <= LIMIT:
            raise ValueError("invalid size")
        if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
            raise ValueError("invalid content type")
        d = json.loads(self.rfile.read(n))
        if not isinstance(d, dict):
            raise ValueError("invalid body")
        return d

    def session_id(self, touch=True):
        cookie = self.headers.get("Cookie", "")
        m = re.search(r"(?:^|;\s*)browser_session=([A-Za-z0-9_-]{43})(?:;|$)", cookie)
        return lookup_session(m.group(1), time.monotonic(), touch) if m else None

    def do_GET(self):
        if self.path == "/health":
            return self.respond(200, {"ok": True, "mode": MODE})
        if MODE == "render":
            assets = {"/": ("index.html", "text/html; charset=utf-8"),
                      "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                      "/style.css": ("style.css", "text/css; charset=utf-8")}
            if self.path in assets:
                name, kind = assets[self.path]
                return self.respond(200, (Path(__file__).parent / name).read_bytes(), kind)
        self.respond(404, {"error": "not found"})

    def do_POST(self):
        try:
            if MODE == "oracle":
                if self.path != "/action":
                    return self.respond(404, {"error": "not found"})
                if not compare(self.headers.get("Authorization", ""), "Bearer " + TOKEN):
                    return self.respond(401, {"error": "unauthorized"})
                d = self.read_json()
                sid = d.get("session")
                if not isinstance(sid, str) or not re.fullmatch(r"[A-Za-z0-9_-]{43}", sid):
                    return self.respond(400, {"error": "セッションが不正です。"})
                pool.prune(time.monotonic())
                if d.get("action") == "close":
                    pool.release(sid)
                    return self.respond(200, {"closed": True})
                if sid not in pool.sessions and d.get("action") != "navigate":
                    return self.respond(400, {"error": "閲覧セッションが休止しました。URLを開き直してください。"})
                return self.respond(200, pool.acquire(sid).perform(d))
            if self.headers.get("X-Browser-Request") != "1":
                return self.respond(403, {"error": "invalid request"})
            d = self.read_json()
            if self.path == "/login":
                now = time.monotonic()
                with SESSION_LOCK:
                    recent = [t for t in AUTH_FAILURES.get("login", []) if now - t < 60]
                    AUTH_FAILURES["login"] = recent
                    if len(recent) >= 8:
                        return self.respond(429, {"error": "60秒後に再試行してください。"})
                    supplied = d.get("password")
                    if not isinstance(supplied, str) or not compare(supplied, PASSWORD):
                        recent.append(now)
                        return self.respond(401, {"error": "パスワードが違います。"})
                    sid = new_session(self.session_id(touch=False), now)
                if sid is None:
                    return self.respond(429, {"error": "現在5人までの同時利用上限に達しています。"})
                return self.respond(200, {"ok": True}, cookie="browser_session=" + sid +
                    "; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=3600")
            sid = self.session_id()
            if not sid:
                return self.respond(401, {"error": "セッションが終了しました。ログインしてください。"})
            if self.path == "/logout":
                with SESSION_LOCK:
                    SESSION.pop(sid, None)
                try:
                    if ORACLE_SLOTS.acquire(blocking=False):
                        try:
                            oracle_call({"action": "close", "session": sid})
                        finally:
                            ORACLE_SLOTS.release()
                except Exception:
                    pass  # Oracle also expires idle sessions independently.
                return self.respond(200, {"ok": True},
                    cookie="browser_session=; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=0")
            if self.path != "/action":
                return self.respond(404, {"error": "not found"})
            if not ORACLE_SLOTS.acquire(blocking=False):
                return self.respond(429, {"error": "混み合っています。もう一度お試しください。"})
            try:
                self.respond(200, oracle_call(dict(d, session=sid)))
            finally:
                ORACLE_SLOTS.release()
        except ValueError as e:
            self.respond(400, {"error": str(e)[:250]})
        except Exception:
            self.respond(503, {"error": "処理できませんでした。接続先とOracleの状態を確認してください。"})

def main():
    if MODE not in ("render", "oracle") or len(TOKEN) < 32:
        raise SystemExit("Set BROWSER_MODE and a random ORACLE_BROWSER_TOKEN (32+ characters)")
    if MODE == "render" and (len(PASSWORD) < 16 or not ORIGIN):
        raise SystemExit("Set BROWSER_PASSWORD (16+ characters) and ORACLE_BROWSER_URL")
    if MODE == "oracle" and not HOSTS:
        raise SystemExit("Set APPROVED_HOSTS")
    # Keep Oracle Playwright operations serialized to limit CPU demand.
    # Render can accept independent clients while Oracle processes queued actions.
    global pool
    if MODE == "oracle":
        pool = BrowserPool()
        server = http.server.HTTPServer(("127.0.0.1", int(os.environ.get("PORT", "18083"))), Handler)
        server.timeout = 1
        while True:
            server.handle_request()
            pool.prune(time.monotonic())
    else:
        server = http.server.ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "10000"))), Handler)
        server.serve_forever()

if __name__ == "__main__":
    main()
