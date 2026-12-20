import asyncio
import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response, StreamingResponse

from .process import FF, LOCAL, DiskSegment, MediaError, run

FALLBACK = Path(__file__).parent / "static/vendor/default.woff2"
FONT_HEADERS = (b"OTTO", b"\0\1\0\0", b"ttcf", b"true", b"typ1", b"wOFF", b"wOF2")


def routes(lib):
    api = APIRouter(prefix="/tracks")
    workers = asyncio.Semaphore(2)
    headers = {
        "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, max-age=3600",
    }

    @api.get("/{key}/sub/{index}")
    async def subtitle(key: str, index: int, plain: bool = False):
        info = await lib.metadata(key)
        m = lib.get(key)
        if not 0 <= index < len(info["subtitles"]):
            raise HTTPException(404)
        sub = info["subtitles"][index]
        source = m.sidecars[sub["external"]] if "external" in sub else m.path
        styled = sub["codec"] in ("ass", "ssa") and not plain
        fmt, mime = ("ass", "text/plain") if styled else ("webvtt", "text/vtt")
        async with workers:
            data = await run(
                [
                    *FF,
                    *LOCAL,
                    "-i",
                    source,
                    "-map",
                    f"0:{sub['index']}",
                    "-f",
                    fmt,
                    "-",
                ],
                # Embedded tracks can require reading the entire MKV.
                timeout=300 if "external" not in sub else 30,
                cap=48 << 20,
            )
        return Response(data, media_type=mime, headers=headers)

    @api.get("/{key}/font/{index}")
    async def font(key: str, index: int):
        info = await lib.metadata(key)
        if not 0 <= index < len(info["fonts"]):
            raise HTTPException(404)
        attachment = info["fonts"][index]
        try:
            async with workers:
                media = lib.get(key)
                # A font collection can exceed 16 MiB. Bound extraction by the
                # actual attachment and source sizes, spilling large fonts to disk.
                source_size = media.signature[0][1]
                data = await run(
                    [
                        *FF,
                        f"-dump_attachment:{attachment['index']}",
                        "pipe:1",
                        *LOCAL,
                        "-i",
                        media.path,
                        "-t",
                        "0",
                        "-f",
                        "null",
                        "-",
                    ],
                    cap=min(attachment["size"] or source_size, source_size),
                    spill=8 << 20,
                )
                if isinstance(data, DiskSegment):
                    prefix = await asyncio.to_thread(next, data.chunks())
                else:
                    prefix = data
                if not prefix.startswith(FONT_HEADERS):
                    raise MediaError("Invalid font header")
        except (MediaError, OSError) as exc:
            # A single failed preload aborts the entire libass worker.
            logging.getLogger(__name__).warning(
                "Using fallback for font %s: %s", index, exc
            )
            return FileResponse(FALLBACK, media_type="font/woff2")
        mime = "application/octet-stream"
        if isinstance(data, DiskSegment):
            return StreamingResponse(
                data.chunks(),
                media_type=mime,
                headers={**headers, "Content-Length": str(len(data))},
            )
        return Response(data, media_type=mime, headers=headers)

    return api
