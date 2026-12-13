import unittest
from unittest.mock import AsyncMock, MagicMock, patch
from public_reader import media_range, Reader
from screencast import CastPage

class Interactive(unittest.IsolatedAsyncioTestCase):
    def test_ranges(self):
        self.assertEqual(media_range("bytes=0-"),"bytes=0-2097151")
        self.assertEqual(media_range("bytes=300-599"),"bytes=300-599")
        for value in ("bytes=10-1","bytes=0-2,5-8","bad"):
            with self.assertRaises(ValueError):
                media_range(value)

    async def test_text(self):
        page=AsyncMock()
        page.url="https://example.org/"
        page.title.return_value="test"
        page.evaluate.return_value=True
        cast=CastPage(AsyncMock(),page)
        cast.started=True
        cast.reader=MagicMock()
        with patch("public_reader.PUBLIC",True):
            await cast.perform({"action":"click","x":20,"y":25})
            page.mouse.click.assert_awaited_once_with(20,25)
            await cast.perform({"action":"text","text":"大阪の天気"})
            page.keyboard.insert_text.assert_awaited_once_with("大阪の天気")
            await cast.perform({"action":"key","key":"Enter"})
            page.keyboard.press.assert_awaited_once_with("Enter")
            with self.assertRaises(ValueError):
                await cast.perform({"action":"key","key":"F12"})
            page.evaluate.return_value=False
            with self.assertRaises(ValueError):
                await cast.perform({"action":"text","text":"a"})

    async def test_post_denied(self):
        reader=Reader()
        self.addAsyncCleanup(reader.client.close)
        route=MagicMock()
        route.request.method="POST"
        route.request.resource_type="fetch"
        route.abort=AsyncMock()
        await reader.resource(route)
        route.abort.assert_awaited_once()

    async def test_video_and_js(self):
        reader=Reader()
        self.addAsyncCleanup(reader.client.close)
        reader.requests=5
        reader.remaining=100
        reader.media_left=100
        url="https://example.org/asset"
        async def chunks(_):
            yield b"abc"
        with patch.object(reader.client,"get") as get,patch("public_reader.PUBLIC",True):
            for kind,mime,status in [("script","text/javascript",200),("media","video/webm",206)]:
                resp=MagicMock(url=url,content_type=mime,status=status,headers={"Content-Type":mime})
                resp.content.iter_chunked=chunks
                get.return_value.__aenter__.return_value=resp
                _,data=await reader.fetch(url,kind)
                self.assertEqual(data["body"],b"abc")
                self.assertEqual(data["status"],status)
            self.assertEqual(get.call_args.kwargs["headers"]["Range"],"bytes=0-2097151")

class Reading(unittest.IsolatedAsyncioTestCase):
    async def test_read_and_find(self):
        page=AsyncMock()
        cast=CastPage(AsyncMock(),page)
        page.evaluate.return_value=True
        self.assertEqual(await cast.perform(dict(action="find", query="大阪",back=True)),{"found":True})
        self.assertEqual(page.evaluate.await_args.args[1],["大阪",True])
        for q in ["",None,"a"*129]:
            with self.assertRaises(ValueError):
                await cast.perform(dict(action="find",query=q))
        page.evaluate.return_value="あ"*60000
        self.assertEqual(len((await cast.perform(dict(action="read")))["text"]),50000)
