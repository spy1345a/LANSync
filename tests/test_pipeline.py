import asyncio
import subprocess

from conftest import generate
from fastapi.testclient import TestClient

from lansync.hardware.capabilities import Device, Hardware
from lansync.library import Library
from lansync.pipeline import Manager
from lansync.server import create_app


def test_seek_fallback(movie):
    hw = Hardware([Device("vaapi", "/nonexistent", decode={"h264"}, encode={"h264"})])
    with TestClient(create_app(movie, hw)) as c:
        url = "/hls/" + c.get("/api/library").json()[0]["id"]
        r = c.get(url + "/encode/2.ts")
        assert r.content[:1] == b"G"
        assert "cpu → H.264 cpu" == c.get(url + "/stats").json()["pipeline"]
        assert len(c.app.state.manager.failed) == 3
        assert c.get(url + "/encode/2.ts").content == r.content


def test_remux(tmp_path):
    f = generate(tmp_path / "a.mkv", audio="ac3")
    with TestClient(create_app(f)) as c:
        url = "/hls/" + c.get("/api/library").json()[0]["id"]
        assert "#EXTINF" in c.get(url + "/copy.m3u8").text
        data = c.get(url + "/copy/1.ts").content
        pts = subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_packets",
                "-show_entries",
                "packet=pts_time",
                "-of",
                "csv=p=0",
                "-",
            ],
            input=data,
        )
        times = [float(line.split(b",")[0]) for line in pts.splitlines() if line]
        assert len(times) == 96 and 4.99 <= min(times) < 5.05 and max(times) < 9.01
        assert c.get(url + "/audio/1.ts?audio=0").content.startswith(b"G")


def test_bluray_remux(tmp_path):
    # CBR filler produces a Blu-ray-sized segment without encoding 4K frames.
    f = generate(
        tmp_path / "peak.mkv",
        duration=7,
        extra=[
            "-b:v",
            "115M",
            "-minrate",
            "115M",
            "-maxrate",
            "115M",
            "-bufsize",
            "115M",
            "-x264-params",
            "nal-hrd=cbr",
            "-force_key_frames",
            "2",
            "-g",
            "96",
        ],
    )
    with TestClient(create_app(f)) as c:
        url = "/hls/" + c.get("/api/library").json()[0]["id"]
        manifest = c.get(url + "/copy.m3u8").text
        assert manifest.count("#EXTINF:") == 3
        segment = c.get(url + "/copy/1.ts")
        assert segment.status_code == 200
        assert segment.content.startswith(b"G") and len(segment.content) > 48 << 20
        assert int(segment.headers["content-length"]) == len(segment.content)
        manager = c.app.state.manager
        assert not manager.cache
        (stored,) = manager.disk_cache.values()
        assert len(stored) == len(segment.content)

        # Eviction must not close a file still being streamed to slower viewers.
        first, second = stored.chunks(), stored.chunks()
        handle = stored.file
        del stored
        manager.disk_cache.clear()
        start = next(first)
        assert start == next(second) == segment.content[: len(start)]
        assert next(first) == segment.content[len(start) : 2 * len(start)]
        first.close()
        assert not handle.closed
        assert next(second) == segment.content[len(start) : 2 * len(start)]
        second.close()
        assert handle.closed


def test_sharing(movie):
    async def exercise():
        lib = Library(movie)
        key, m = next(iter(lib.items.items()))
        await lib.metadata(key)
        manager = Manager(Hardware(), 1)
        jobs = [manager.get((key, "encode", -1, -1, 0), m, 0, 4) for _ in range(4)]
        data = await asyncio.gather(*jobs)
        assert all(d is data[0] for d in data)
        assert not manager.jobs and not manager.refs
        await manager.close()

    asyncio.run(exercise())
