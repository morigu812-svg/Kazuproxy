"""Offline Chromium smoke test. Run as the Oracle service account."""
import asyncio
import base64
import app
from screencast import CastPool


async def exercise(cast, index):
    # Supply all content locally. No external site or user data is needed.
    await cast.page.set_content(
        f'<title>Session {index}</title><body style="height:2500px;'
        f'background:linear-gradient(#{index}08,white)">Session {index}</body>')
    await cast.start_cast()
    first = await cast.frame("", 0, wait=10)
    jpeg = base64.b64decode(first["image"], validate=True)
    if not jpeg.startswith(b"\xff\xd8") or not jpeg.endswith(b"\xff\xd9"):
        raise RuntimeError("Invalid JPEG")
    result = await cast.perform({"action": "scroll", "delta": 500})
    if result["title"] != f"Session {index}":
        raise RuntimeError("Unexpected session title")
    async with asyncio.timeout(10):
        cursor = first
        while True:
            cursor = await cast.frame(cast.stream, cursor["seq"])
            if cursor.get("image") and cursor["image"] != first["image"]:
                break
    return cast.stream, first["image"]


async def main():
    pool = CastPool()
    try:
        pages = [await pool.acquire(str(i)) for i in range(app.MAX_SESSIONS)]
        results = await asyncio.gather(*(exercise(p, i) for i, p in enumerate(pages)))
        if any(len(set(column)) != len(pages) for column in zip(*results)):
            raise RuntimeError("Duplicate frame or stream")
        try:
            await pool.acquire("overflow")
        except ValueError:
            pass
        else:
            raise RuntimeError("Session limit failed")
    finally:
        await pool.close()
    print(f"PASS: {len(pages)} sessions, distinct JPEGs, scroll updates and capacity")


if __name__ == "__main__":
    asyncio.run(main())
