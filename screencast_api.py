"""Authenticated HTTPS API behind a trusted TLS ingress; CDP is never exposed."""
import asyncio
import logging
from playwright.async_api import TimeoutError as BrowserTimeout
REQUEST_LIMIT = 29
import os
import re
import time
from aiohttp import web
import app
import public_reader as reader
from screencast import CastPool
from static_api import https_origin

PATHS = frozenset({"/api/login", "/api/session", "/api/action", "/api/frame", "/api/logout"})
HEADERS = frozenset({"authorization", "content-type", "x-browser-request"})
ACTIONS = frozenset({"navigate", "click", "back", "forward", "reload", "scroll", "text", "key", "find", "read"})

def bearer(request):
    match = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})", request.headers.get("Authorization", ""))
    return match.group(1) if match else None

def reply(data, status=200):
    return web.json_response(data, status=status)

@web.middleware
async def security(request, handler):
    allowed = request.path in PATHS and request.headers.get("Origin") == request.app["origin"]
    try:
        if request.path == "/health" and request.method == "GET":
            response = reply({"ok": True, "mode": "cdp-screencast"})
        elif request.path == "/ready" and request.method == "GET":
            ready = request.app["pool"].ready()
            response = reply({"chromium": ready}, 200 if ready else 503)
        elif request.path not in PATHS:
            response = reply({"error": "not found"}, 404)
        elif not allowed:
            response = reply({"error": "許可されていない接続元です。"}, 403)
        elif request.method == "OPTIONS":
            requested = {h.strip().lower() for h in request.headers.get(
                "Access-Control-Request-Headers", "").split(",") if h.strip()}
            if request.headers.get("Access-Control-Request-Method") != "POST" or not requested.issubset(HEADERS):
                response = reply({"error": "許可されていない通信です。"}, 403)
            else:
                response = web.Response(status=204, headers={
                    "Access-Control-Allow-Methods": "POST",
                    "Access-Control-Allow-Headers": "Authorization, Content-Type, X-Browser-Request",
                    "Access-Control-Max-Age": "300"})
        elif request.method != "POST" or request.headers.get("X-Browser-Request") != "1":
            response = reply({"error": "許可されていない通信です。"}, 403)
        else:
            async with asyncio.timeout(REQUEST_LIMIT):
                response = await handler(request)
    except (TimeoutError, BrowserTimeout):
        stage = request.get("stage", "API通信")
        logging.warning("Timeout: %s", stage)
        response = reply({"error": stage + "に時間がかかっています。もう一度お試しください。"}, 504)
    except web.HTTPRequestEntityTooLarge:
        response = reply({"error": "リクエストが大きすぎます。"}, 413)
    except ValueError as exc:
        response = reply({"error": str(exc)[:250]}, 400)
    except Exception:
        response = reply({"error": "Oracleで処理できませんでした。再試行してください。"}, 503)
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    if request.path in PATHS:
        response.headers["Vary"] = "Origin"
        if allowed:
            response.headers["Access-Control-Allow-Origin"] = request.app["origin"]
    return response

async def body(request):
    if request.content_type != "application/json":
        raise ValueError("invalid content type")
    data = await request.json()
    if not isinstance(data, dict):
        raise ValueError("invalid body")
    return data

async def cleanup_once(server):
    with app.SESSION_LOCK:
        app.prune_sessions(time.monotonic())
    pool = server["pool"]
    for sid in list(pool.sessions):
        if sid not in app.SESSION:
            await pool.release(sid)

async def api(request):
    pool = request.app["pool"]
    path = request.path
    data = await body(request)
    now = time.monotonic()
    if path == "/api/login":
        if request.app["password"] is None:
            if not reader.allowed(data.get("url")):
                return reply({"error": "許可されたHTTPSサイトのURLを入力してください。"}, 400)
            sid = app.new_session(bearer(request), now)
            if sid is None:
                return reply({"error": "同時利用の上限に達しています。"}, 429)
            return reply({"session": sid, "idle_seconds": app.IDLE_SECONDS})
        recent = [t for t in app.AUTH_FAILURES.get("login", []) if now - t < 60]
        app.AUTH_FAILURES["login"] = recent
        if len(recent) >= 8:
            return reply({"error": "60秒後に再試行してください。"}, 429)
        supplied = data.get("password")
        if not isinstance(supplied, str) or not app.compare(supplied, request.app["password"]):
            recent.append(now)
            return reply({"error": "パスワードが違います。"}, 401)
        sid = app.new_session(bearer(request), now)
        if sid is None:
            return reply({"error": "同時利用の上限に達しています。"}, 429)
        return reply({"session": sid, "idle_seconds": app.IDLE_SECONDS})
    # Receiving frames must not keep an unattended browser alive.
    sid = app.lookup_session(bearer(request), now, touch=path != "/api/frame")
    if not sid:
        return reply({"error": "セッションが終了しました。URLを開き直してください。"}, 401)
    if path == "/api/session":
        return reply({"ok": True, "active": sid in pool.sessions})
    if path == "/api/logout":
        with app.SESSION_LOCK:
            app.SESSION.pop(sid, None)
        # Maintenance closes invalidated contexts without delaying logout.
        return reply({"ok": True})
    if path == "/api/frame":
        page = pool.sessions.get(sid)
        if not page:
            return reply({"inactive": True})
        after, stream = data.get("after", 0), data.get("stream", "")
        if type(after) is not int or not 0 <= after <= 2**53-1 or not isinstance(stream, str) or len(stream) > 32:
            raise ValueError("フレーム位置が不正です。")
        pending = request.app["frame_waiters"]
        if sid in pending:
            return reply({"error": "画面の受信処理中です。"}, 429)
        pending.add(sid)
        try:
            result = await page.frame(stream, after)
            if not app.lookup_session(sid, time.monotonic(), touch=False):
                return reply({"error": "セッションが終了しました。"}, 401)
            if pool.sessions.get(sid) is not page:
                return reply({"inactive": True})
            return reply(result)
        finally:
            pending.discard(sid)
    action = data.get("action")
    if not isinstance(action, str) or action not in ACTIONS:
        raise ValueError("未対応の操作です。")
    if action == "navigate" and not reader.allowed(data.get("url")):
        raise ValueError("公開HTTPSサイトのURLを入力してください。")
    pending = request.app["action_waiters"]
    if sid in pending:
        return reply({"error": "前の操作を処理中です。"}, 429)
    pending.add(sid)
    try:
        request["stage"] = "セッション整理"
        with app.SESSION_LOCK:
            app.prune_sessions(time.monotonic())
        if sid not in pool.sessions and action != "navigate":
            return reply({"error": "閲覧セッションが休止しました。URLを開き直してください。"}, 400)
        request["stage"] = "ブラウザの起動"
        started = time.monotonic()
        fresh = sid not in pool.sessions
        page = await pool.acquire(sid)
        acquired = time.monotonic()
        launch = pool.launch_ms if fresh else 0
        if not app.lookup_session(sid, time.monotonic(), touch=False):
            await pool.release(sid)
            return reply({"error": "セッションが終了しました。"}, 401)
        request["stage"] = "ページの読み込み" if action == "navigate" else "画面操作"
        result = await page.perform(data)
        if action == "navigate":
            result["timing_ms"] = {"acquire":round((acquired-started)*1000),
                                   "launch_in_acquire":launch,
                                   "navigate_and_cast":round((time.monotonic()-acquired)*1000)}
        return reply(result)
    finally:
        pending.discard(sid)

async def maintain(server):
    async def run():
        while True:
            try:
                await cleanup_once(server)
            except Exception:
                pass
            await asyncio.sleep(1)
    async def warm():
        delay = 2
        while True:
            try:
                await asyncio.wait_for(server["pool"].warm(), 30)
                delay = 2
            except Exception:
                delay = min(30, delay * 2)
                logging.warning("Chromium startup failed; retrying in %ss", delay)
            await asyncio.sleep(delay)
    warming = asyncio.create_task(warm())
    task = asyncio.create_task(run())
    try:
        yield
    finally:
        task.cancel()
        warming.cancel()
        await asyncio.gather(task, warming, return_exceptions=True)
        await server["pool"].close()

def create_app(origin, password, pool=None):
    server = web.Application(middlewares=[security], client_max_size=app.LIMIT)
    server["origin"] = https_origin(origin)
    server["password"] = password
    server["pool"] = pool if pool is not None else CastPool()
    server["frame_waiters"] = set()
    server["action_waiters"] = set()
    for path in PATHS:
        server.router.add_route("*", path, api)
    server.router.add_route("*", "/health", api)
    server.cleanup_ctx.append(maintain)
    return server

def main():
    origin = os.environ.get("KAZUPROXY_STATIC_ORIGIN", "")
    password = os.environ.get("BROWSER_PASSWORD", "")
    if os.getenv("KAZUPROXY_GUEST") == "1":
        password = None
    if (password is not None and len(password) < 16) or not app.HOSTS:
        raise SystemExit("Set BROWSER_PASSWORD (16+ characters) and APPROVED_HOSTS")
    web.run_app(create_app(origin, password), host="127.0.0.1",
                port=int(os.environ.get("PORT", "18083")), access_log=None)

if __name__ == "__main__":
    main()
