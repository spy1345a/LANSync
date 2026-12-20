import asyncio
import hashlib
import json
import os
import re
from collections import OrderedDict
from dataclasses import dataclass, field
from fractions import Fraction
from pathlib import Path

from fastapi import HTTPException

from .process import FF, LOCAL, MediaError, run

VIDEO = {
    "mp4",
    "mkv",
    "webm",
    "avi",
    "mov",
    "mpeg",
    "mpg",
    "m4v",
    "ts",
    "m2ts",
    "mts",
    "flv",
    "wmv",
    "ogv",
    "ogg",
    "3gp",
    "3g2",
    "vob",
    "mxf",
    "dv",
    "rm",
    "rmvb",
    "f4v",
    "asf",
    "h264",
    "hevc",
    "m2v",
}
SUB = {
    "srt": "subrip",
    "ass": "ass",
    "ssa": "ssa",
    "vtt": "webvtt",
    "sup": "hdmv_pgs_subtitle",
    "idx": "dvd_subtitle",
}


def revision(p):
    if p.resolve() != p or not p.is_file():
        raise ValueError("Not a regular local path")
    st = p.stat()
    return (str(p), st.st_size, st.st_mtime_ns, st.st_ino)


def title(p):
    return re.sub(r"[._]+", " ", p.stem).strip() or p.name


FONT_TYPES = {
    "font/ttf": "ttf",
    "font/otf": "otf",
    "font/collection": "ttc",
    "font/woff": "woff",
    "font/woff2": "woff2",
    "application/x-truetype-font": "ttf",
    "application/x-font-ttf": "ttf",
    "application/vnd.ms-opentype": "otf",
    "application/x-font-opentype": "otf",
    "application/font-woff": "woff",
}
FONT_FORMATS = {"ttf", "otf", "ttc", "otc", "woff", "woff2"}


def fonts(streams):
    for stream in streams:
        if stream["codec_type"] != "attachment":
            continue
        tags = {k.lower(): v for k, v in stream.get("tags", {}).items()}
        codec = stream.get("codec_name")
        if codec not in FONT_FORMATS:
            mime = tags.get("mimetype", "").lower()
            codec = (
                FONT_TYPES.get(mime)
                or Path(tags.get("filename", "")).suffix.lower()[1:]
            )
        if codec in FONT_FORMATS:
            yield {
                **track(stream),
                "codec": codec,
                "size": stream.get("extradata_size"),
            }


def track(s):
    tags = s.get("tags", {})
    return {
        "index": s["index"],
        "codec": s.get("codec_name", "unknown"),
        "language": tags.get("language", ""),
        "title": tags.get("title", ""),
        "channels": s.get("channels"),
        "default": bool(s.get("disposition", {}).get("default")),
    }


@dataclass
class Media:
    path: Path
    sidecars: list
    signature: tuple
    meta: dict = field(default_factory=dict)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    keys: list | None = None

    def valid(self):
        try:
            return self.signature == tuple(
                revision(Path(rev[0])) for rev in self.signature
            )
        except (OSError, ValueError):
            return False

    async def probe(self):
        if self.meta:
            return self.meta
        data = json.loads(
            await run(
                [
                    "ffprobe",
                    "-v",
                    "error",
                    *LOCAL,
                    "-show_streams",
                    "-show_format",
                    "-of",
                    "json",
                    self.path,
                ]
            )
        )
        streams = data["streams"]

        def tracks(kind):
            return [track(s) for s in streams if s["codec_type"] == kind]

        v = next(
            (
                s
                for s in streams
                if s["codec_type"] == "video"
                and not s.get("disposition", {}).get("attached_pic")
            ),
            None,
        )
        if not v:
            raise MediaError("No video")
        subs = tracks("subtitle")
        for i, p in enumerate(self.sidecars):
            subs.append(
                {
                    "index": 0,
                    "external": i,
                    "codec": SUB[p.suffix.lower()[1:]],
                    "title": p.name,
                }
            )
        fmt = data["format"]
        rate = v.get("avg_frame_rate", "0")
        self.meta = {
            "video": v["index"],
            "codec": v["codec_name"],
            "profile": v.get("profile"),
            "level": v.get("level"),
            "pixel": v.get("pix_fmt"),
            "width": v["width"],
            "height": v["height"],
            "fps": float(Fraction(rate)) if rate != "0/0" else 0,
            "duration": float(fmt.get("duration", v.get("duration", 0))),
            "start": float(fmt.get("start_time", 0)),
            "bitrate": int(fmt.get("bit_rate", 0)),
            "audio": tracks("audio"),
            "subtitles": subs,
            "fonts": list(fonts(streams)),
        }
        return self.meta


class Library:
    def __init__(self, root):
        self.root = Path(root).resolve()
        self.single = self.root.is_file()
        self.items = {}
        self.pending = set()
        self.workers = asyncio.Semaphore(3)
        self.images = asyncio.Semaphore(1)
        self.thumbs = OrderedDict()
        self.replace(self.discover())

    def discover(self):
        items = {}
        folder = self.root.parent if self.single else self.root
        for directory, _, files in os.walk(folder, followlinks=False):
            base = Path(directory)
            subs = [
                base / name
                for name in files
                if Path(name).suffix.lower()[1:] in SUB
                and not (base / name).is_symlink()
            ]
            for name in files:
                p = base / name
                if (self.single and p != self.root) or p.suffix.lower()[
                    1:
                ] not in VIDEO:
                    continue
                sides = sorted(
                    s
                    for s in subs
                    if s.name.casefold().startswith(p.stem.casefold() + ".")
                )
                companions = []
                for s in sides.copy():
                    if s.suffix.lower() == ".idx":
                        pair = s.with_suffix(".sub")
                        if not pair.is_file() or pair.is_symlink():
                            sides.remove(s)
                        else:
                            companions.append(pair)
                try:
                    sig = tuple(revision(f) for f in [p, *sides, *companions])
                except (OSError, ValueError):
                    continue
                key = hashlib.sha256(repr(sig).encode()).hexdigest()[:32]
                items[key] = self.items.get(key) or Media(p, sides, sig)
            if self.single:
                break
        return dict(
            sorted(
                items.items(),
                key=lambda t: [
                    int(x) if x.isdigit() else x
                    for x in re.split(r"(\d+)", t[1].path.name.casefold())
                ],
            )
        )

    def replace(self, items, *, automatic=False):
        if automatic:
            # New files must have the same signature on two consecutive scans.
            pending = items.keys() - self.items.keys() - self.pending
            for key in pending:
                del items[key]
            self.pending = pending
        else:
            self.pending.clear()
        self.items = items

    def get(self, key):
        m = self.items.get(key)
        if not m or not m.valid():
            raise HTTPException(404, "Unknown or changed video; refresh library")
        return m

    async def metadata(self, key):
        m = self.get(key)
        if m.meta:
            return m.meta
        async with m.lock, self.workers:
            if not m.valid():
                raise MediaError("Source changed")
            try:
                return await m.probe()
            except (ValueError, KeyError, ZeroDivisionError) as exc:
                raise MediaError("Invalid metadata") from exc

    def listing(self):
        return [
            {
                "id": k,
                "name": m.path.name,
                "title": title(m.path),
                "size": m.signature[0][1],
                "modified": m.signature[0][2],
                "format": m.path.suffix[1:].lower(),
            }
            for k, m in self.items.items()
        ]

    async def thumbnail(self, key, decoder=()):
        m = self.get(key)
        info = await self.metadata(key)
        async with self.images:
            if not m.valid():
                raise MediaError("Source changed")
            if key not in self.thumbs:
                for args, at in [(decoder, info["duration"] * 0.17), ((), 0)]:
                    try:
                        data = await run(
                            [
                                *FF,
                                *args,
                                "-ss",
                                str(at),
                                *LOCAL,
                                "-i",
                                m.path,
                                "-map",
                                f"0:{info['video']}",
                                "-frames:v",
                                "1",
                                "-vf",
                                "scale=440:-2,thumbnail=8",
                                "-f",
                                "mjpeg",
                                "-",
                            ],
                            timeout=12,
                        )
                        if data:
                            self.thumbs[key] = data
                            while sum(map(len, self.thumbs.values())) > 24 << 20:
                                self.thumbs.popitem(last=False)
                            break
                    except MediaError:
                        continue
            if key not in self.thumbs:
                raise MediaError("Thumbnail unavailable")
            self.thumbs.move_to_end(key)
            return self.thumbs[key]
