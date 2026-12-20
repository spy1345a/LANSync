import subprocess
from struct import pack

from fastapi.testclient import TestClient

from lansync.server import create_app


def test_bitmap_overlay(movie):
    # One 40x10 white PGS bitmap, then a clear display set.
    def packet(t, kind, data=b""):
        return b"PG" + pack(">IIBH", int(t * 90000), 0, kind, len(data)) + data

    pixels = bytes([1] * 40 + [0, 0]) * 10
    movie.with_suffix(".sup").write_bytes(
        packet(
            0.5,
            22,
            pack(">HHBHBBBBHBBHH", 320, 180, 32, 0, 128, 0, 0, 1, 0, 0, 0, 20, 20),
        )
        + packet(0.5, 23, pack(">BBHHHH", 1, 0, 20, 20, 40, 10))
        + packet(0.5, 20, bytes([0, 0, 1, 235, 128, 128, 255]))
        + packet(
            0.5,
            21,
            bytes([0, 0, 0, 192])
            + (len(pixels) + 4).to_bytes(3, "big")
            + pack(">HH", 40, 10)
            + pixels,
        )
        + packet(0.5, 128)
        + packet(3, 22, pack(">HHBHBBBB", 320, 180, 32, 1, 0, 0, 0, 0))
        + packet(3, 128)
    )
    with TestClient(create_app(movie)) as c:
        key = c.get("/api/library").json()[0]["id"]
        url = f"/hls/{key}/encode/0.ts"

        def white(burn):
            segment = c.get(url, params={"burn": burn}).content
            raw = subprocess.check_output(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    "-",
                    "-ss",
                    "1",
                    "-vf",
                    "crop=30:6:22:22",
                    "-frames:v",
                    "1",
                    "-pix_fmt",
                    "gray",
                    "-f",
                    "rawvideo",
                    "-",
                ],
                input=segment,
            )
            return sum(raw) / len(raw) > 240

        assert white(0)
        assert not white(-1)


def test_tracks(movie):
    s = movie.with_suffix(".en.srt")
    s.write_text("1\n00:00:01,000 --> 00:00:03,000\nHello\n")
    f = movie.with_suffix(".mkv")
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            movie,
            "-i",
            s,
            "-map",
            "0",
            "-map",
            "0:a",
            "-map",
            "1",
            "-map",
            "1",
            "-c",
            "copy",
            "-c:s:1",
            "ass",
            f,
        ],
        check=True,
    )
    with TestClient(create_app(f)) as c:
        key = c.get("/api/library").json()[0]["id"]
        info = c.get("/api/info/" + key).json()
        assert len(info["audio"]) == 2
        for i, marker in enumerate(["WEBVTT", "Dialogue:", "WEBVTT"]):
            r = c.get(f"/tracks/{key}/sub/{i}")
            assert marker in r.text and "Hello" in r.text
        plain = c.get(f"/tracks/{key}/sub/1?plain=true")
        assert plain.text.startswith("WEBVTT") and "Hello" in plain.text
