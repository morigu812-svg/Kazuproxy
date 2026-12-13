"""Static-site API. Launch behind an authenticated, rate-limited TLS ingress.

This is a restricted, read-only approved-host browser, not a general proxy.
"""
import os
import re
import time
import http.server
import urllib.parse
import app

API_PATHS = frozenset({"/api/login", "/api/session", "/api/action", "/api/logout"})
ALLOWED_HEADERS = frozenset({"authorization", "content-type", "x-browser-request"})
pool = None

def https_origin(value):
    if not isinstance(value, str) or not re.fullmatch(r"https://[A-Za-z0-9.-]+(?::[0-9]{1,5})?", value):
        raise ValueError("Expected an HTTPS origin without a path, query, or fragment")
    parsed = urllib.parse.urlsplit(value)
    if not parsed.hostname or parsed.port == 0:
        raise ValueError("Invalid HTTPS origin")
    host = parsed.hostname.lower()
    if not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", host):
        raise ValueError("Invalid hostname")
    if ".." in host:
        raise ValueError("Invalid hostname")
    return "https://" + host + (":" + str(parsed.port) if parsed.port not in (None, 443) else "")

STATIC_ORIGIN = os.environ.get("KAZUPROXY_STATIC_ORIGIN", "")
PASSWORD = os.environ.get("BROWSER_PASSWORD", "")

class StaticHandler(app.Handler):
    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def origin_allowed(self):
        return bool(STATIC_ORIGIN and self.headers.get("Origin") == STATIC_ORIGIN)

    def end_headers(self):
        if self.path in API_PATHS:
            self.send_header("Vary", "Origin")
            if self.origin_allowed():
                self.send_header("Access-Control-Allow-Origin", STATIC_ORIGIN)
        super().end_headers()

    def do_OPTIONS(self):
        if self.path not in API_PATHS:
            return self.respond(404, {"error": "not found"})
        requested = {h.strip().lower() for h in self.headers.get(
            "Access-Control-Request-Headers", "").split(",") if h.strip()}
        if (not self.origin_allowed()
                or self.headers.get("Access-Control-Request-Method") != "POST"
                or not requested.issubset(ALLOWED_HEADERS)):
            return self.respond(403, {"error": "許可されていない接続元です。"})
        self.send_response(204)
        self.send_header("Access-Control-Allow-Methods", "POST")
        self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, X-Browser-Request")
        self.send_header("Access-Control-Max-Age", "300")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self):
        if self.path == "/health":
            return self.respond(200, {"ok": True, "mode": "static-api"})
        return self.respond(404, {"error": "not found"})

    def bearer(self):
        m = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})", self.headers.get("Authorization", ""))
        return m.group(1) if m else None

    def do_POST(self):
        if self.path not in API_PATHS:
            return self.respond(404, {"error": "not found"})
        if not self.origin_allowed() or self.headers.get("X-Browser-Request") != "1":
            return self.respond(403, {"error": "許可されていない接続元です。"})
        try:
            data = self.read_json()
            now = time.monotonic()
            if self.path == "/api/login":
                recent = [t for t in app.AUTH_FAILURES.get("login", []) if now - t < 60]
                app.AUTH_FAILURES["login"] = recent
                if len(recent) >= 8:
                    return self.respond(429, {"error": "60秒後に再試行してください。"})
                supplied = data.get("password")
                if not isinstance(supplied, str) or not app.compare(supplied, PASSWORD):
                    recent.append(now)
                    return self.respond(401, {"error": "パスワードが違います。"})
                sid = app.new_session(self.bearer(), now)
                if sid is None:
                    return self.respond(429, {"error": "同時利用の上限に達しています。"})
                return self.respond(200, {"session": sid, "idle_seconds": app.IDLE_SECONDS})
            sid = app.lookup_session(self.bearer(), now)
            if not sid:
                return self.respond(401, {"error": "セッションが終了しました。ログインしてください。"})
            if self.path == "/api/session":
                return self.respond(200, {"ok": True, "active": sid in pool.sessions})
            if self.path == "/api/logout":
                app.SESSION.pop(sid, None)
                pool.release(sid)
                return self.respond(200, {"ok": True})
            action = data.get("action")
            if action not in ("navigate", "click", "back", "forward", "reload", "scroll", "snapshot"):
                raise ValueError("未対応の操作です。")
            if action == "navigate" and not app.approved_url(data.get("url")):
                raise ValueError("許可リストに含まれるHTTPSサイトのみ閲覧できます。")
            cleanup()
            if sid not in pool.sessions and action != "navigate":
                return self.respond(400, {"error": "閲覧セッションが休止しました。URLを開き直してください。"})
            # Never trust a browser context identifier supplied in the body.
            return self.respond(200, pool.acquire(sid).perform(data))
        except ValueError as exc:
            return self.respond(400, {"error": str(exc)[:250]})
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception:
            return self.respond(503, {"error": "Oracleで処理できませんでした。再試行してください。"})

def cleanup():
    now = time.monotonic()
    with app.SESSION_LOCK:
        app.prune_sessions(now)
    pool.prune(now)
    for sid in list(pool.sessions):
        if sid not in app.SESSION:
            pool.release(sid)

def main():
    global STATIC_ORIGIN, pool
    STATIC_ORIGIN = https_origin(STATIC_ORIGIN)
    if len(PASSWORD) < 16:
        raise SystemExit("Set BROWSER_PASSWORD (16+ characters)")
    if not app.HOSTS:
        raise SystemExit("Set APPROVED_HOSTS to approved exact hosts")
    pool = app.BrowserPool()
    server = http.server.HTTPServer(("127.0.0.1", int(os.environ.get("PORT", "18083"))), StaticHandler)
    server.timeout = 1
    try:
        while True:
            cleanup()
            server.handle_request()
    finally:
        server.server_close()
        for sid in list(pool.sessions):
            pool.release(sid)

if __name__ == "__main__":
    main()
