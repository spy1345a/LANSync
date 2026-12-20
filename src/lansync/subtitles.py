import asyncio

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from .process import FF, LOCAL, MediaError, run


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
        attachment = info["fonts"][index]["index"]
        async with workers:
            data = await run(
                [
                    *FF,
                    f"-dump_attachment:{attachment}",
                    "pipe:1",
                    *LOCAL,
                    "-i",
                    lib.get(key).path,
                    "-t",
                    "0",
                    "-f",
                    "null",
                    "-",
                ],
                cap=16 << 20,
            )
        if not data.startswith((b"OTTO", b"\0\1\0\0", b"ttcf")):
            raise MediaError("Invalid font")
        return Response(data, media_type="application/octet-stream", headers=headers)

    return api
