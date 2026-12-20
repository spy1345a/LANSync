import itertools
import math

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response, StreamingResponse

from .process import LOCAL, DiskSegment, MediaError, run

HLS = "application/vnd.apple.mpegurl"
STEP = 4


async def timeline(m, copy):
    duration = m.meta["duration"]
    if not 0 < duration <= 604800:
        raise MediaError("Unsupported duration")
    if not copy:
        return [*range(0, math.ceil(duration), STEP), duration]
    # Stream-copy boundaries must be random access points, not arbitrary seconds.
    async with m.lock:
        if m.keys is None:
            keys = [0.0]
            pending = b""
            # Leave room for bitrate peaks and the wait for the next keyframe.
            bitrate = m.meta["bitrate"]
            interval = min(STEP, max(1, (24 << 20) * 8 / bitrate)) if bitrate else STEP

            def packets(chunk):
                nonlocal pending
                *lines, pending = (pending + chunk).split(b"\n")
                if len(pending) > 65536:
                    raise MediaError("Invalid packet index")
                for line in lines:
                    pts, _, flags = line.partition(b",")
                    if b"K" in flags and pts != b"N/A":
                        try:
                            t = float(pts) - m.meta["start"]
                        except ValueError:
                            continue
                        if keys[-1] + interval - 0.1 <= t < duration - 0.15:
                            keys.append(t)

            await run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    *LOCAL,
                    "-select_streams",
                    str(m.meta["video"]),
                    "-show_packets",
                    "-show_entries",
                    "packet=pts_time,flags",
                    "-of",
                    "csv=p=0",
                    m.path,
                ],
                consume=packets,
                timeout=60,
            )
            keys.append(duration)
            m.keys = keys
        return m.keys


def playlist(times, link):
    lengths = [b - a for a, b in itertools.pairwise(times)]
    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:3",
        "#EXT-X-PLAYLIST-TYPE:VOD",
        f"#EXT-X-TARGETDURATION:{math.ceil(max(lengths))}",
        "#EXT-X-MEDIA-SEQUENCE:0",
    ]
    for i, length in enumerate(lengths):
        lines.extend([f"#EXTINF:{length:.6f},", link(i)])
    return "\n".join([*lines, "#EXT-X-ENDLIST", ""])


def routes(lib, manager):
    api = APIRouter(prefix="/hls")

    async def validate(key, mode, audio, burn):
        info = await lib.metadata(key)
        if mode not in ("copy", "encode", "audio") or (
            mode == "copy" and info["codec"] not in ("h264", "hevc")
        ):
            raise HTTPException(400, "Invalid mode")
        if not -1 <= audio < len(info["audio"]) or (mode == "audio" and audio < 0):
            raise HTTPException(400, "Invalid audio track")
        if burn != -1 and (
            mode != "encode"
            or not 0 <= burn < len(info["subtitles"])
            or info["subtitles"][burn]["codec"]
            not in ("dvd_subtitle", "hdmv_pgs_subtitle")
        ):
            raise HTTPException(400, "Invalid bitmap track")
        return lib.get(key)

    @api.get("/{key}/master.m3u8")
    async def master(key: str, mode: str, audio: int = -1, burn: int = -1):
        m = await validate(key, mode, audio, burn)
        if mode == "audio":
            raise HTTPException(400)
        text = "#EXTM3U\n#EXT-X-VERSION:3\n"
        if audio >= 0:
            text += f'#EXT-X-MEDIA:TYPE=AUDIO,GROUP-ID="a",NAME="Selected",DEFAULT=YES,AUTOSELECT=YES,URI="audio.m3u8?audio={audio}"\n'
        text += f"#EXT-X-STREAM-INF:BANDWIDTH={m.meta['bitrate'] or 6000000}"
        if audio >= 0:
            text += ',AUDIO="a"'
        return Response(text + f"\n{mode}.m3u8?burn={burn}\n", media_type=HLS)

    @api.get("/{key}/{mode}.m3u8")
    async def manifest(key: str, mode: str, audio: int = -1, burn: int = -1):
        m = await validate(key, mode, audio, burn)
        async with manager.indexing:
            times = await timeline(m, mode == "copy")
        return Response(
            playlist(times, lambda i: f"{mode}/{i}.ts?audio={audio}&burn={burn}"),
            media_type=HLS,
        )

    @api.get("/{key}/{mode}/{index}.ts")
    async def segment(
        request: Request,
        key: str,
        mode: str,
        index: int,
        audio: int = -1,
        burn: int = -1,
    ):
        m = await validate(key, mode, audio, burn)
        async with manager.indexing:
            times = await timeline(m, mode == "copy")
        if not 0 <= index < len(times) - 1:
            raise HTTPException(404)
        identity = (key, mode, audio if mode == "audio" else -1, burn, index)
        data = await manager.get(identity, m, times[index], times[index + 1], request)
        headers = {"Cache-Control": "private, max-age=300"}
        if isinstance(data, DiskSegment):
            headers["Content-Length"] = str(len(data))
            return StreamingResponse(
                data.chunks(), media_type="video/mp2t", headers=headers
            )
        return Response(data, media_type="video/mp2t", headers=headers)

    @api.get("/{key}/stats")
    async def stats(key: str, burn: int = -1):
        lib.get(key)
        return manager.stats.get((key, burn), {})

    return api
