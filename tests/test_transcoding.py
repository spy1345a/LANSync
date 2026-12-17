import json
import subprocess

import pytest
from conftest import generate
from fastapi.testclient import TestClient

from lansync.hardware import detect
from lansync.hardware.capabilities import Hardware
from lansync.server import create_app


def inspect(data):
    return json.loads(
        subprocess.check_output(
            ["ffprobe", "-v", "error", "-show_streams", "-of", "json", "pipe:0"],
            input=data,
        )
    )["streams"][0]


@pytest.mark.parametrize(
    "codec,extra",
    [
        ("libx265", ["-x265-params", "pools=none:log-level=error"]),
        ("libaom-av1", ["-cpu-used", "8"]),
    ],
)
def test_software(tmp_path, codec, extra):
    f = generate(tmp_path / "video.mkv", codec=codec, duration=5, extra=extra)
    with TestClient(create_app(f)) as c:
        url = "/hls/" + c.get("/api/library").json()[0]["id"]
        stream = inspect(c.get(url + "/encode/1.ts").content)
        assert stream["codec_name"] == "h264"
        assert abs(float(stream["start_time"]) - 5) < 0.1


@pytest.mark.parametrize("backend", ["vaapi", "qsv", "nvenc"])
def test_real_hardware(movie, backend):
    hw = detect(backend)
    devices = [d for d in hw.devices if "h264" in d.decode & d.encode]
    if not devices:
        pytest.skip(f"No verified {backend} H.264 GPU")
    with TestClient(create_app(movie, Hardware(devices))) as c:
        url = "/hls/" + c.get("/api/library").json()[0]["id"]
        assert inspect(c.get(url + "/encode/1.ts").content)["codec_name"] == "h264"
        assert c.get(url + "/stats").json()["pipeline"].count(backend) == 2
        if backend == "vaapi":
            # Decode on the verified GPU without offering its encoder.
            for device in devices:
                device.encode.clear()
            assert inspect(c.get(url + "/encode/0.ts").content)["codec_name"] == "h264"
            assert c.get(url + "/stats").json()["pipeline"] == "vaapi → H.264 cpu"
            # Withdraw the verified render node between two real requests.
            for device in devices:
                device.encode.add("h264")
                device.device = "/missing-render-node"
            recovered = inspect(c.get(url + "/encode/2.ts").content)
            assert abs(float(recovered["start_time"]) - 9) < 0.1
            assert c.get(url + "/stats").json()["pipeline"] == "cpu → H.264 cpu"
