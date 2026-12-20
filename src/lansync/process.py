import asyncio
from io import BytesIO

FF = [
    "ffmpeg",
    "-nostdin",
    "-hide_banner",
    "-loglevel",
    "error",
    "-filter_threads",
    "2",
]
LOCAL = [
    "-protocol_whitelist",
    "file",
    "-format_whitelist",
    "mov,matroska,webm,avi,mpeg,mpegts,flv,asf,ogg,h264,hevc,m4v,mpegvideo,dv,rm,mxf,asf_o,3gp,3g2,mj2,mp4,m4a,srt,ass,webvtt,vobsub,sup",
]


class MediaError(Exception):
    pass


async def run(args, cap=4 << 20, timeout=30, progress=None, consume=None):
    p = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )

    async def errors():
        tail = b""
        while chunk := await p.stderr.read(4096):
            if progress:
                progress(chunk.decode(errors="replace"))
            tail = (tail + chunk)[-2048:]
        return tail.decode(errors="replace")

    err = asyncio.create_task(errors())
    try:
        async with asyncio.timeout(timeout):
            data = BytesIO()
            while chunk := await p.stdout.read(65536):
                if consume:
                    consume(chunk)
                    await asyncio.sleep(0)
                    continue
                if data.tell() + len(chunk) > cap:
                    raise MediaError("Media output exceeds size limit")
                data.write(chunk)
            if await p.wait():
                raise MediaError(await err or f"{args[0]} exited {p.returncode}")
            return data.getvalue()
    except TimeoutError as exc:
        raise MediaError("Processing timed out") from exc
    finally:
        if p.returncode is None:
            try:
                p.kill()
            except ProcessLookupError:
                pass
            await p.stdout.read()
            await p.wait()
        await err
