"""Offline smoke test using a one-second silent black WebM sample."""
import asyncio
import base64
import os
os.environ["KAZUPROXY_PUBLIC_READER"]="1"
from screencast import CastPool
SAMPLE=base64.b64decode("GkXfo59ChoEBQveBAULygQRC84EIQoKEd2VibUKHgQJChYECGFOAZwEAAAAAAAIsEU2bdLpNu4tTq4QVSalmU6yBoU27i1OrhBZUrmtTrIHWTbuMU6uEElTDZ1OsggEjTbuMU6uEHFO7a1OsggIW7AEAAAAAAABZAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAVSalmsCrXsYMPQkBNgIxMYXZmNjEuNy4xMDNXQYxMYXZmNjEuNy4xMDNEiYhAj0AAAAAAABZUrmvIrgEAAAAAAAA/14EBc8WI7ZwmqOljeUKcgQAitZyDdW5kiIEAhoVWX1ZQOIOBASPjg4QO5rKA4JCwgSC6gSCagQJVsIRVuYEBElTDZ/tzc59jwIBnyJlFo4dFTkNPREVSRIeMTGF2ZjYxLjcuMTAzc3PWY8CLY8WI7ZwmqOljeUJnyKFFo4dFTkNPREVSRIeUTGF2YzYxLjE5LjEwMSBsaWJ2cHhnyKFFo4hEVVJBVElPTkSHkzAwOjAwOjAxLjAwMDAwMDAwMAAfQ7Z17ueBAKOkgQAAgDACAJ0BKiAAIAAARwiFhYiFhIgCAgAHkPPJwP7/q1CAo5WBAPoAsQEABRCsABgAGFgv9AAIcACjlYEB9ACxAQAFEKwAGAAYWC/0AAhwAKOVgQLuALEBAAUQrAAYABhYL/QACHAAHFO7a5G7j7OBALeK94EB8YIBo/CBAw==")

async def main():
    pool=CastPool()
    try:
        cast=await pool.acquire("local")
        async def fixture(url,kind,byte_range=None):
            if kind=="document":
                markup="""<meta charset=utf-8><input style="position:absolute;top:0;left:0;width:180px;height:40px">
                <video muted playsinline src="/sample.webm"></video>
                <article>Reading check</article><script>document.title="JS OK";</script>"""
                return url,dict(status=200,body=markup,content_type="text/html")
            if kind=="media":
                return url,dict(status=200,body=SAMPLE,content_type="video/webm")
            raise ValueError()
        cast.reader.fetch=fixture
        result=await cast.perform({"action":"navigate","url":"https://example.org/"})
        assert result["title"]=="JS OK"
        assert "Reading check" in (await cast.perform({"action":"read"}))["text"]
        assert (await cast.perform({"action":"find","query":"Reading check"}))["found"]
        await cast.perform({"action":"click","x":25,"y":20})
        await cast.perform({"action":"text","text":"日本語"})
        assert await cast.page.input_value("input")=="日本語"
        await cast.page.evaluate("document.querySelector('video').play()")
        await cast.page.wait_for_function("document.querySelector('video').currentTime > 0")
        print("JS + INPUT + WEBM OK")
    finally:
        await pool.close()

asyncio.run(asyncio.wait_for(main(),timeout=60))
