import asyncio
import os
import sys
import tempfile
import weakref
from io import BytesIO
from pathlib import Path
from threading import Lock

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


def segment_file():
    # /tmp is often tmpfs on Linux. Prefer the user's cache filesystem there
    # unless the operator explicitly selected a temporary directory.
    if sys.platform.startswith("linux") and not os.environ.get("TMPDIR"):
        try:
            cache = os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache"
            return tempfile.TemporaryFile(dir=cache)
        except (OSError, RuntimeError):
            pass
    return tempfile.TemporaryFile()


class DiskSegment:
    """A temporary segment shared by the cache and independently paced readers."""

    def __init__(self):
        self.file = segment_file()
        # Eviction can race an active transfer. The last owner releases the file.
        weakref.finalize(self, self.file.close)
        self.lock = Lock()
        self.size = 0

    def __len__(self):
        return self.size

    def write(self, data):
        self.file.write(data)
        self.size += len(data)

    def chunks(self):
        # StreamingResponse runs this iterator in its worker pool. Keep a
        # separate offset per viewer and never hold the lock across a yield.
        offset = 0
        while offset < self.size:
            with self.lock:
                self.file.seek(offset)
                chunk = self.file.read(256 << 10)
            if not chunk:
                raise OSError("Truncated temporary segment")
            offset += len(chunk)
            yield chunk


async def run(args, cap=4 << 20, timeout=30, progress=None, consume=None, spill=None):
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
    disk = None
    try:
        async with asyncio.timeout(timeout):
            data = BytesIO()
            size = 0
            while chunk := await p.stdout.read(65536):
                if consume:
                    consume(chunk)
                    await asyncio.sleep(0)
                    continue
                size += len(chunk)
                if size > cap:
                    raise MediaError("Media output exceeds size limit")
                data.write(chunk)
                # Batch writes after spilling rather than dispatching a thread
                # for every small pipe read. Small segments never touch disk.
                if spill and data.tell() >= (spill if disk is None else 1 << 20):
                    if disk is None:
                        disk = await asyncio.to_thread(DiskSegment)
                    await asyncio.to_thread(disk.write, data.getvalue())
                    data = BytesIO()
            if await p.wait():
                raise MediaError(await err or f"{args[0]} exited {p.returncode}")
            if disk is not None:
                await asyncio.to_thread(disk.write, data.getvalue())
                await asyncio.to_thread(disk.file.flush)
                return disk
            return data.getvalue()
    except TimeoutError as exc:
        raise MediaError("Processing timed out") from exc
    except OSError as exc:
        raise MediaError(f"Cannot store temporary media: {exc}") from exc
    finally:
        if p.returncode is None:
            try:
                p.kill()
            except ProcessLookupError:
                pass
            await p.stdout.read()
            await p.wait()
        await err
