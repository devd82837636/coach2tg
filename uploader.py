import asyncio, os, sys, time
import aiohttp
from pyrogram.errors import FloodWait
import config
from utils import human, safe_name, cleanup

CHUNK = 1 << 16
MAX_TRIES = 3


async def _download(item, dest, quality, status_cb=None):
    if item.kind == "pdf":
        async with aiohttp.ClientSession() as s:
            async with s.get(item.url, headers=item.headers) as r:
                r.raise_for_status()
                with open(dest, "wb") as f:
                    async for ch in r.content.iter_chunked(CHUNK):
                        f.write(ch)
        return dest

    fmt = f"bv*[height<={quality}]+ba/b[height<={quality}]/b"
    cmd = [sys.executable, "-m", "yt_dlp", "--no-warnings", "--no-playlist",
           "--no-check-certificates", "-f", fmt, "--concurrent-fragments", "4",
           "-o", dest]
    for k, v in (item.headers or {}).items():
        cmd += ["--add-header", f"{k}: {v}"]
    cmd.append(item.url)

    proc = await asyncio.create_subprocess_exec(
        *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    tail = []
    while True:
        line = await proc.stdout.readline()
        if not line:
            break
        tail.append(line.decode(errors="ignore"))
        tail[:] = tail[-25:]
        if status_cb and len(tail) % 5 == 0:
            await status_cb()
    await proc.wait()

    if proc.returncode != 0 or not os.path.exists(dest):
        if os.path.exists(dest):
            return dest
        raise RuntimeError("yt-dlp failed: " + "".join(tail)[-300:])
    return dest


async def _send(pyro, item, tmp, chat_id, caption, thumb, up_cb, status):
    kw = dict(chat_id=chat_id, caption=caption, progress=up_cb)
    if thumb and os.path.exists(thumb):
        kw["thumb"] = thumb

    for attempt in range(1, MAX_TRIES + 1):
        try:
            if item.kind == "pdf":
                return await pyro.send_document(
                    document=tmp, file_name=safe_name(item.title) + ".pdf", **kw)
            return await pyro.send_video(
                video=tmp, supports_streaming=True,
                file_name=safe_name(item.title) + ".mp4", **kw)
        except FloodWait as e:
            if attempt == MAX_TRIES:
                raise
            wait = e.value + 3
            await status(f"flood wait, retry {attempt}/{MAX_TRIES - 1} in {wait}s")
            await asyncio.sleep(wait)


async def upload_job(pyro, chat_id, items, batch_name, quality, thumb, progress):
    sent = failed = skipped = 0
    total = len(items)
    quality = quality or "720"

    for i, item in enumerate(items, 1):
        ext = ".pdf" if item.kind == "pdf" else ".mp4"
        tmp = os.path.join(config.WORKDIR, f"{int(time.time()*1000)}{ext}")

        async def status(text, _i=i, _t=item.title):
            await progress(_i, total, _t, text, 0, 0)

        try:
            await progress(i, total, item.title, "downloading", 0, 0)

            async def size_cb():
                try:
                    await progress(i, total, item.title, "downloading",
                                   os.path.getsize(tmp), 0)
                except Exception:
                    pass

            await _download(item, tmp, quality, size_cb)
            size = os.path.getsize(tmp)

            if size > config.TG_LIMIT:
                skipped += 1
                await progress(i, total, item.title, "too big", size, size)
                cleanup(tmp)
                continue

            caption = f"{batch_name}\n\n{i}/{total} — {item.title}"[:1024]

            async def up_cb(cur, tot):
                await progress(i, total, item.title, "uploading", cur, tot)

            await _send(pyro, item, tmp, chat_id, caption, thumb, up_cb, status)
            sent += 1
        except Exception as e:
            failed += 1
            try:
                await status(f"failed: {str(e)[:120]}")
            except Exception:
                pass
        finally:
            cleanup(tmp)
            await asyncio.sleep(1)

    return {"sent": sent, "failed": failed, "skipped": skipped}
