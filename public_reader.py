"""Read public web documents for an offline, script-free browser."""
import asyncio
import ipaddress
import os
import re
import socket
import time
from urllib.parse import urljoin
import aiohttp
from yarl import URL
import app

PUBLIC = os.getenv("KAZUPROXY_PUBLIC_READER") == "1"
SELF = {"129.225.206.77"}
LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
DENIED = ("localhost", "local", "internal", "home.arpa", "onion", "invalid", "test",
          "kazuproxy.onrender.com", "linkbase.freemyip.com", "linkbase-osaka.81e1ce4d.nip.io")

def allowed(url):
    if not PUBLIC:
        return app.approved_url(url)
    if not isinstance(url,str) or len(url)>2048 or re.search(r"[\x00-\x20\x7f\\]",url):
        return False
    try:
        u=URL(url)
        host=u.raw_host or ""
        labels=host.split(".")
        return (u.scheme=="https" and u.port==443 and u.raw_user is None and
                u.raw_password is None and 1<len(labels) and len(host)<=253 and
                all(LABEL.fullmatch(part) for part in labels) and
                re.fullmatch("[a-z][a-z0-9-]*",labels[-1]) is not None and
                not labels[-1].startswith("0x") and
                not any(host==d or host.endswith("."+d) for d in DENIED))
    except (ValueError,UnicodeError):
        return False

def public_address(addr):
    ip=ipaddress.ip_address(addr)
    return (ip.version==4 and ip.is_global and not ip.is_multicast and
            not ip.is_reserved and str(ip) not in SELF and
            ip not in ipaddress.ip_network("192.0.0.0/24"))

class PublicDNS(aiohttp.resolver.ThreadedResolver):
    async def resolve(self,host,port=0,family=socket.AF_INET):
        rows=await super().resolve(host+".",port,socket.AF_INET)
        if not rows or not all(public_address(row["host"]) for row in rows):
            raise OSError("Non-public destination")
        return rows

class Reader:
    def __init__(self):
        self.client=aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(resolver=PublicDNS(),family=socket.AF_INET,limit=5),
            cookie_jar=aiohttp.DummyCookieJar(),trust_env=False,auto_decompress=False,
            headers={"Accept-Encoding":"identity","User-Agent":"Kazuproxy-Reader/1.0"},
            timeout=aiohttp.ClientTimeout(total=10,connect=5))
        self.requests=0
        self.remaining=0
        self.last=0
        self.history=[]
        self.cursor=-1

    async def fetch(self,url,kind):
        for _ in range(6):
            if not allowed(url) or self.requests<=0 or self.remaining<=0:
                raise ValueError("公開HTTPSページの取得条件を満たしていません。")
            self.requests-=1
            async with self.client.get(URL(url),allow_redirects=False) as response:
                if response.status in (301,302,303,307,308):
                    url=urljoin(url,response.headers["Location"])
                    continue
                mime=response.content_type
                if response.headers.get("Content-Encoding","identity").lower()!="identity":
                    raise ValueError("この圧縮形式には対応していません。")
                if response.status!=200:
                    raise ValueError(f"閲覧先から HTTP {response.status} が返されました。")
                if not ((kind=="document" and mime in ("text/html","text/plain","application/xhtml+xml"))
                        or (kind=="stylesheet" and mime=="text/css")
                        or (kind in ("image","document") and mime.startswith("image/"))
                        or (kind=="font" and mime.startswith("font/"))):
                    raise ValueError("このファイル形式は表示できません。")
                body=bytearray()
                async for chunk in response.content.iter_chunked(65536):
                    self.remaining-=len(chunk)
                    if self.remaining<0 or len(body)+len(chunk)>5*1024*1024:
                        raise ValueError("ページのサイズが上限を超えました。")
                    body.extend(chunk)
                headers={"Content-Type":response.headers["Content-Type"],"X-Content-Type-Options":"nosniff"}
                if kind=="document":
                    headers["Content-Security-Policy"]="script-src 'none'; frame-src 'none'; object-src 'none'; form-action 'none'; connect-src 'none'"
                elif kind=="font":
                    headers["Access-Control-Allow-Origin"]="*"
                return str(response.url),dict(headers=headers,body=bytes(body),status=200)
        raise ValueError("転送回数が多すぎます。")

    async def move(self,page,action):
        target=self.cursor+{"back":-1,"forward":1,"reload":0}[action]
        if 0<=target<len(self.history):
            await self.navigate(page,self.history[target],target)

    async def navigate(self,page,url,target=None):
        if time.monotonic()-self.last<1:
            raise ValueError("少し待ってから開いてください。")
        self.last=time.monotonic()
        self.requests=80
        self.remaining=20*1024*1024
        try:
            async with asyncio.timeout(13):
                final,document=await self.fetch(url,"document")
        except (aiohttp.ClientError,KeyError,OSError) as exc:
            raise ValueError("公開ページに接続できませんでした。") from exc
        async def deliver(route):
            if (route.request.resource_type=="document" and route.request.method=="GET"
                    and route.request.frame==page.main_frame):
                await route.fulfill(**document)
            else:
                await route.fallback()
        if page.url.split("#")[0]==final.split("#")[0]:
            await page.goto("about:blank")
        match=re.compile(r"^https://")
        await page.route(match,deliver)
        try:
            await page.goto(final,wait_until="domcontentloaded")
        finally:
            await page.unroute(match,deliver)
        if target is None:
            self.history=(self.history[:self.cursor+1]+[final])[-100:]
            self.cursor=len(self.history)-1
        else:
            self.history[target]=final
            self.cursor=target

    async def resource(self,route):
        req=route.request
        if req.method=="GET" and req.resource_type in ("stylesheet","image","font"):
            try:
                _,payload=await self.fetch(req.url,req.resource_type)
            except (aiohttp.ClientError,ValueError,OSError,KeyError,RuntimeError):
                pass
            else:
                await route.fulfill(**payload)
                return
        await route.abort()
