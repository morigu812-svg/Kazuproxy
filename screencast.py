"""CDP rendering of approved, read-only websites. No public CDP endpoint."""
import asyncio
import os
import secrets
import time
import app
import public_reader as reader

FRAME_WAIT = 4
FRAME_LIMIT = 1_800_000

class CastPage:
    def __init__(self, context, page):
        self.reader = None
        self.context = context
        self.page = page
        self.cdp = None
        self.started = False
        self.closed = False
        self.stream = secrets.token_hex(12)
        self.seq = 0
        self.latest = None
        self.updated = asyncio.Event()
        self.action_lock = asyncio.Lock()

    @classmethod
    async def create(cls, browser):
        context = await browser.new_context(
            viewport={"width": app.W, "height": app.H}, device_scale_factor=1,
            offline=reader.PUBLIC, service_workers="block", accept_downloads=False, java_script_enabled=reader.PUBLIC)
        try:
            async def restrict(route):
                if reader.allowed(route.request.url) and route.request.method in ("GET", "HEAD"):
                    await route.continue_()
                else:
                    await route.abort()
            async def deny_socket(ws):
                await ws.close()
            if not reader.PUBLIC:
                await context.route("**/*", restrict)
            await context.route_web_socket("**/*", deny_socket)
            page = await context.new_page()
            async def deny_popup(p):
                if p != page:
                    await p.close()
            async def deny_download(d):
                await d.cancel()
            context.on("page", deny_popup)
            page.on("download", deny_download)
            page.set_default_timeout(5000)
            page.set_default_navigation_timeout(12000)
            cast = cls(context, page)
            if reader.PUBLIC:
                cast.reader = reader.Reader()
                await context.route("**/*", cast.reader.resource)
            return cast
        except BaseException:
            await asyncio.wait_for(context.close(), 3)
            raise

    async def on_frame(self, event):
        # Keep only the newest image, regardless of how slowly the client reads.
        try:
            image = event.get("data")
            url = self.page.url
            if (not self.closed and (url == "about:blank" or reader.allowed(url))
                    and isinstance(image, str) and 0 < len(image) <= FRAME_LIMIT):
                self.seq += 1
                self.latest = {"stream": self.stream, "seq": self.seq, "image": image, "url": url}
                self.updated.set()
        finally:
            # Acknowledge every event, including discarded frames.
            if self.cdp and not self.closed:
                try:
                    await self.cdp.send("Page.screencastFrameAck", {"sessionId": event["sessionId"]})
                except Exception:
                    pass

    async def start_cast(self):
        if self.started:
            return
        self.cdp = await self.context.new_cdp_session(self.page)
        self.cdp.on("Page.screencastFrame", self.on_frame)
        try:
            await asyncio.wait_for(self.cdp.send("Page.startScreencast", {
                "format": "jpeg", "quality": 75, "maxWidth": app.W,
                "maxHeight": app.H, "everyNthFrame": 1
            }), timeout=8)
        except BaseException:
            await asyncio.wait_for(self.cdp.detach(), 2)
            self.cdp = None
            raise
        self.started = True

    async def frame(self, stream, after, wait=FRAME_WAIT):
        deadline = time.monotonic() + wait
        while not self.closed:
            latest = self.latest
            if latest and (stream != self.stream or latest["seq"] > after):
                return latest
            self.updated.clear()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            try:
                await asyncio.wait_for(self.updated.wait(), timeout=remaining)
            except asyncio.TimeoutError:
                break
        if self.closed:
            return {"inactive": True}
        return {"unchanged": True, "stream": self.stream, "seq": self.seq}

    async def navigate(self,url):
        if self.reader:
            await self.reader.navigate(self.page,url)
        else:
            await self.page.goto(url,wait_until="domcontentloaded")

    async def perform(self, data):
        if self.closed:
            raise ValueError("閲覧セッションが終了しました。")
        if self.action_lock.locked():
            raise ValueError("前の操作を処理中です。")
        async with self.action_lock:
            if self.closed:
                raise ValueError("閲覧セッションが終了しました。")
            action = data.get("action")
            p = self.page
            warning = ""
            if action == "navigate":
                url = data.get("url")
                if not reader.allowed(url):
                    raise ValueError("閲覧可能なHTTPSサイトのURLを入力してください。")
                self.latest = None
                await self.navigate(url)
            elif action == "click":
                x, y = data.get("x"), data.get("y")
                if (type(x) not in (int, float) or type(y) not in (int, float)
                        or not (0 <= x < app.W and 0 <= y < app.H)):
                    raise ValueError("操作位置が不正です。")
                if self.reader:
                    await p.mouse.click(x,y)
                else:
                    hit = await p.evaluate("""([x,y]) => {
                        const e=document.elementFromPoint(x,y);
                        const a=e && e.closest('a[href]');
                        return a && a.href;
                    }""", [x, y])
                    if hit and reader.allowed(hit):
                        await self.navigate(hit)
                    elif hit:
                        warning = "リンク先は閲覧許可の対象外です。"
            elif action == "find":
                query = data.get("query")
                if not isinstance(query, str) or not 1 <= len(query.strip()) <= 128 or len(query)>128:
                    raise ValueError("検索語は1〜128文字で入力してください。")
                found = await p.evaluate("([q,b]) => window.find(q,false,b,true)",
                                         [query, data.get("back") is True])
                return {"found": found is True}
            elif action == "read":
                content = await p.evaluate("""() => {
                    const el=document.querySelector('article,main,[role=main]') || document.body;
                    return (el?.innerText || '').slice(0,50000);
                }""")
                return {"text": content[:50000] if isinstance(content,str) else ""}
            elif action in ("text","key") and self.reader:
                editable = await p.evaluate("""() => {
                    const e=document.activeElement;
                    return !!e && (e.isContentEditable ||
                        e.matches('textarea,input:not([type]),input[type=text],input[type=search],input[type=url]'))
                        && !e.disabled && !e.readOnly;
                }""")
                if not editable:
                    raise ValueError("先にページ内の検索欄やテキスト欄をタップしてください。")
                if action=="text":
                    text=data.get("text")
                    if not isinstance(text,str) or not 1<=len(text)<=1000:
                        raise ValueError("文字数は1〜1000文字です。")
                    await p.keyboard.insert_text(text)
                else:
                    key=data.get("key")
                    if key not in ("Enter","Backspace","ArrowLeft","ArrowRight","Control+a"):
                        raise ValueError("未対応のキーです。")
                    await p.keyboard.press(key)
            elif self.reader and action in ("back","forward","reload"):
                await self.reader.move(p,action)
            elif action == "back":
                await p.go_back(wait_until="domcontentloaded")
            elif action == "forward":
                await p.go_forward(wait_until="domcontentloaded")
            elif action == "reload":
                await p.reload(wait_until="domcontentloaded")
            elif action == "scroll":
                delta = data.get("delta")
                if type(delta) not in (int, float) or not -1400 <= delta <= 1400:
                    raise ValueError("スクロール量が不正です。")
                await p.mouse.move(app.W / 2, app.H / 2)
                await p.mouse.wheel(0, delta)
            else:
                raise ValueError("未対応の操作です。")
            if p.url != "about:blank" and not reader.allowed(p.url):
                self.latest = None
                await p.goto("about:blank")
                raise ValueError("許可外への移動を中止しました。")
            await self.start_cast()
            return {"url": p.url, "title": (await p.title())[:200],
                    "warning": warning, "stream": self.stream}

    async def close(self):
        async with self.action_lock:
            if self.closed:
                return
            self.closed = True
            self.latest = None
            self.updated.set()
            if self.cdp:
                try:
                    await asyncio.wait_for(self.cdp.send("Page.stopScreencast"), timeout=3)
                except Exception:
                    pass
            if self.reader:
                await self.reader.client.close()
            await asyncio.wait_for(self.context.close(), 3)

class CastPool:
    def __init__(self, factory=None):
        self.sessions = {}
        self.lock = asyncio.Lock()
        self.pw = None
        self.browser = None
        self.factory = factory
        self.launch_ms = 0

    async def discard_sessions(self):
        stale=list(self.sessions.values())
        self.sessions.clear()
        for page in stale:
            if isinstance(page, CastPage) and page.reader:
                await page.reader.client.close()

    async def ensure_browser(self):
        if self.browser is not None and not self.browser.is_connected():
            await self.shutdown_browser()
            await self.discard_sessions()
        self.launch_ms = 0
        started = time.monotonic()
        if self.browser is None:
            from playwright.async_api import async_playwright
            self.pw = await async_playwright().start()
            try:
                self.browser = await self.pw.chromium.launch(
                    headless=True, chromium_sandbox=True, timeout=15000,
                    executable_path=os.getenv("CHROMIUM_EXECUTABLE") or None,
                    args=["--disable-background-networking", "--disable-quic",
                          "--disable-dev-shm-usage"])
            except BaseException:
                await asyncio.wait_for(self.pw.stop(), 3)
                self.pw = None
                raise
            self.launch_ms = round((time.monotonic()-started)*1000)

    async def warm(self):
        if self.factory or self.ready():
            return
        async with self.lock:
            await self.ensure_browser()

    def ready(self):
        return self.browser is not None and self.browser.is_connected()

    async def acquire(self, sid):
        async with self.lock:
            if self.browser is not None and not self.browser.is_connected():
                await self.discard_sessions()
                await self.shutdown_browser()
            if sid in self.sessions:
                return self.sessions[sid]
            if len(self.sessions) >= app.MAX_SESSIONS:
                raise ValueError("同時利用の上限に達しています。")
            if self.factory:
                page = await self.factory()
            else:
                await self.ensure_browser()
                try:
                    page = await CastPage.create(self.browser)
                except BaseException:
                    if not self.sessions:
                        await self.shutdown_browser()
                    raise
            self.sessions[sid] = page
            return page

    async def release(self, sid):
        async with self.lock:
            page = self.sessions.pop(sid, None)
            if page:
                try:
                    await page.close()
                except BaseException:
                    if not self.sessions:
                        await self.shutdown_browser()
                    raise

    async def shutdown_browser(self):
        browser, pw = self.browser, self.pw
        self.browser = self.pw = None
        try:
            if browser:
                await asyncio.wait_for(browser.close(), 3)
        finally:
            if pw:
                await asyncio.wait_for(pw.stop(), 3)

    async def close(self):
        for sid in list(self.sessions):
            await self.release(sid)
        async with self.lock:
            await self.shutdown_browser()
