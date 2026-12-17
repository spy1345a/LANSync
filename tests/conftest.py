import subprocess

import pytest


def generate(file, codec="libx264", audio="aac", duration=14, extra=()):
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "testsrc2=size=320x180:rate=24",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440",
            "-t",
            str(duration),
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-c:v",
            codec,
            "-threads",
            "2",
            "-g",
            "48",
            "-c:a",
            audio,
            *extra,
            file,
        ],
        check=True,
    )
    return file


@pytest.fixture
def movie(tmp_path):
    return generate(tmp_path / "-試験 #2.mp4")
