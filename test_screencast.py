import asyncio
import unittest
from unittest.mock import AsyncMock, Mock, patch
from aiohttp.test_utils import TestClient, TestServer
import app
from screencast import CastPage, CastPool
from screencast_api import create_app

class FrameTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.page = Mock()
        self.page.url = "https://example.org/"
        self.cast = CastPage(AsyncMock(), self.page)
        self.cast.cdp = AsyncMock()
        self.patcher = patch.object(app, "HOSTS", frozenset({"example.org"}))
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    async def test_latest_only_and_ack(self):
        await self.cast.on_frame({"sessionId": 1, "data": "first"})
        await self.cast.on_frame({"sessionId": 2, "data": "second"})
        data = await self.cast.frame("", 0)
        self.assertEqual((data["seq"], data["image"]), (2, "second"))
        self.assertEqual(self.cast.cdp.send.await_count, 2)
        data = await self.cast.frame(self.cast.stream, 2, wait=0)
        self.assertTrue(data["unchanged"])
        self.assertNotIn("image", data)

    async def test_wait_for_update(self):
        waiter = asyncio.create_task(self.cast.frame("", 0, wait=1))
        await asyncio.sleep(0)
        await self.cast.on_frame({"sessionId": 1, "data": "fresh"})
        self.assertEqual((await waiter)["image"], "fresh")

    async def test_disallowed_frame_not_returned(self):
        self.page.url = "https://not-approved.test"
        await self.cast.on_frame({"sessionId": 1, "data": "blocked"})
        self.assertTrue((await self.cast.frame("", 0, wait=0))["unchanged"])
        self.cast.cdp.send.assert_awaited_once()

    async def test_close_wakes_waiter(self):
        waiter = asyncio.create_task(self.cast.frame("", 0, wait=1))
        await asyncio.sleep(0)
        await self.cast.close()
        self.assertTrue((await waiter)["inactive"])

class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        app.SESSION.clear()
        app.AUTH_FAILURES.clear()
        self.pages = []
        async def factory():
            page = AsyncMock()
            page.perform.return_value = {"url": "https://example.org", "stream": "example"}
            page.frame.return_value = {"seq": 1, "image": "test"}
            self.pages.append(page)
            return page
        self.pool = CastPool(factory=factory)
        self.origin = "https://kazuproxy.onrender.com"
        self.client = TestClient(TestServer(create_app(self.origin, "test-password-123456", self.pool)))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)
        self.patcher = patch.object(app, "HOSTS", frozenset({"example.org"}))
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    async def request(self, path, data=None, token=None, origin=None):
        headers = {"Origin": origin or self.origin, "X-Browser-Request": "1"}
        if token:
            headers["Authorization"] = "Bearer " + token
        async with self.client.post("/api/" + path, json=data or {}, headers=headers) as r:
            return r.status, await r.json()

    async def login(self):
        status, data = await self.request("login", {"password": "test-password-123456"})
        self.assertEqual(status, 200)
        return data["session"]

    async def test_frame_auth_and_isolation(self):
        self.assertEqual((await self.request("frame"))[0], 401)
        self.assertEqual((await self.request("login", origin="https://wrong.test"))[0], 403)
        one, two = await self.login(), await self.login()
        action = {"action": "navigate", "url": "https://example.org"}
        self.assertEqual((await self.request("action", dict(action, session=two), one))[0], 200)
        self.assertEqual((await self.request("action", action, two))[0], 200)
        self.pages[0].frame.return_value = {"image": "one"}
        self.pages[1].frame.return_value = {"image": "two"}
        self.assertEqual((await self.request("frame", token=one))[1]["image"], "one")
        self.assertEqual((await self.request("frame", token=two))[1]["image"], "two")
        await self.request("logout", token=one)
        self.assertEqual((await self.request("frame", token=one))[0], 401)
        self.assertEqual((await self.request("frame", token=two))[0], 200)

    async def test_timeout_releases_waiter(self):
        token = await self.login()
        data = {"action":"navigate","url":"https://example.org"}
        page = await self.pool.acquire(token)
        async def stalled(*args):
            await asyncio.sleep(5)
        page.perform.side_effect = stalled
        with patch("screencast_api.REQUEST_LIMIT", 0.1):
            status, result = await self.request("action", data, token)
        self.assertEqual(status, 504)
        self.assertIn("ページの読み込み",result["error"])
        page.perform.side_effect = None
        self.assertEqual((await self.request("action", data, token))[0],200)

    async def test_guest(self):
        url = {"url":"https://example.org/"}
        self.assertEqual((await self.request("login",url))[0],401)
        with patch.dict(self.client.server.app, {"password":None}):
            self.assertEqual((await self.request("login",{"url":"https://bad.test"}))[0],400)
            self.assertFalse(app.SESSION)
            status, guest = await self.request("login",url)
            self.assertEqual(status,200)
            self.assertEqual((await self.request("session",token=guest["session"]))[0],200)
            self.assertEqual((await self.request("frame"))[0],401)
            self.assertEqual((await self.request("logout",token=guest["session"]))[0],200)

    async def test_approved_only(self):
        token = await self.login()
        self.assertEqual((await self.request("action", {"action": "navigate", "url": "https://bad.test"}, token))[0], 400)
        self.assertEqual(self.pages, [])

    async def test_frames_do_not_extend_expiry(self):
        token = await self.login()
        original = app.SESSION[token]
        await self.request("frame", token=token)
        self.assertEqual(app.SESSION[token], original)


class ConcurrentFrameTests(unittest.IsolatedAsyncioTestCase):
    async def test_idle_browser_reuse_until_shutdown(self):
        pool = CastPool()
        browser = Mock()
        browser.close = AsyncMock()
        pool.browser = browser
        one, two = AsyncMock(), AsyncMock()
        with patch.object(CastPage, "create", AsyncMock(side_effect=[one,two])):
            self.assertIs(await pool.acquire("a"),one)
            await pool.release("a")
            one.close.assert_awaited_once()
            await pool.warm()
            browser.close.assert_not_awaited()
            self.assertIs(await pool.acquire("b"),two)
            await pool.release("b")
            with patch("screencast.time.monotonic",return_value=999999999):
                await pool.warm()
                browser.close.assert_not_awaited()
            await pool.close()
            browser.close.assert_awaited_once()
            self.assertIsNone(pool.browser)

    async def test_disconnected_browser_restarts(self):
        pool = CastPool()
        old = Mock()
        old.is_connected.return_value = False
        old.close = AsyncMock()
        pool.browser = old
        pool.sessions["stale"] = Mock()
        with patch("playwright.async_api.async_playwright") as start:
            pw = AsyncMock()
            fresh = Mock()
            fresh.is_connected.return_value = True
            pw.chromium.launch.return_value = fresh
            start.return_value.start = AsyncMock(return_value=pw)
            await pool.warm()
            await pool.warm()
            self.assertFalse(pool.sessions)
            self.assertIs(pool.browser, fresh)
            pw.chromium.launch.assert_awaited_once()

    async def test_five_streams(self):
        async def factory():
            page = Mock(url="about:blank")
            cast = CastPage(AsyncMock(), page)
            cast.cdp = AsyncMock()
            return cast

        with patch.object(app, "MAX_SESSIONS", 5):
            pool = CastPool(factory)
            self.addAsyncCleanup(pool.close)
            pages = await asyncio.gather(*(pool.acquire(i) for i in range(5)))
            with self.assertRaises(ValueError):
                await pool.acquire(5)
            waiting = [asyncio.create_task(p.frame("", 0, wait=2)) for p in pages]
            await asyncio.sleep(0)
            await asyncio.gather(*(p.on_frame({"sessionId": 1, "data": str(i)})
                                   for i, p in reversed(list(enumerate(pages)))))
            frames = await asyncio.gather(*waiting)
            self.assertEqual([f["image"] for f in frames], list("01234"))
            self.assertEqual(len({f["stream"] for f in frames}), 5)
            await pool.release(2)
            replacement = await pool.acquire(5)
            self.assertIsNone(replacement.latest)
            self.assertTrue(pages[2].closed)

if __name__ == "__main__":
    unittest.main()
