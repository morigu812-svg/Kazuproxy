import unittest
from unittest.mock import patch, MagicMock, AsyncMock
import public_reader as r

class ReaderTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.object(r,"PUBLIC",True))

    def test_urls(self):
        for h in ["www.example.com","docs.python.org","日本語.jp"]:
            self.assertTrue(r.allowed("https://"+h+"/a?test=1"))
        for h in ["localhost","127.0.0.1","[::1]","127.1","2130706433","x.internal",
                  "a@site.org","a.org:8443","a.org\\@example.com","169.254.169.254","a.local"]:
            self.assertFalse(r.allowed("https://"+h),h)
        self.assertFalse(r.allowed("http://www.example.com"))
        self.assertFalse(r.allowed("file:///etc/passwd"))

    def test_ips(self):
        self.assertTrue(r.public_address("1.1.1.1"))
        for ip in ["129.225.206.77","10.1.1.1","127.0.0.1","169.254.169.254","172.16.0.1","::1","224.1.1.1","100.64.0.1"]:
            self.assertFalse(r.public_address(ip))

    async def test_mixed_dns(self):
        dns=r.PublicDNS()
        with patch.object(r.aiohttp.resolver.ThreadedResolver,"resolve",new=AsyncMock(return_value=[{"host":"1.1.1.1"},{"host":"10.0.0.1"}])):
            with self.assertRaises(OSError):
                await dns.resolve("example.com",443)

    async def test_redirect(self):
        reader=r.Reader()
        self.addAsyncCleanup(reader.client.close)
        reader.requests=5
        reader.remaining=5000
        response=MagicMock(status=302,headers={"Location":"https://127.0.0.1/"})
        with patch.object(reader.client,"get") as get:
            get.return_value.__aenter__.return_value=response
            with self.assertRaises(ValueError):
                await reader.fetch("https://example.org/","document")
            get.assert_called_once()

    async def test_history(self):
        reader=r.Reader()
        self.addAsyncCleanup(reader.client.close)
        page=AsyncMock()
        page.url="about:blank"
        async def fake(url,kind):
            return url,{}
        with patch.object(reader,"fetch",fake):
            for url in ("https://example.org/","https://example.com/"):
                reader.last=0
                await reader.navigate(page,url)
            for action,pos in (("back",0),("forward",1),("reload",1)):
                reader.last=0
                await reader.move(page,action)
                self.assertEqual(reader.cursor,pos)
