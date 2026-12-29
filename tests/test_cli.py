import pytest

from lansync.cli import options


def test_paths(tmp_path):
    f = tmp_path / "日本 #1.mp4"
    f.touch()
    assert options(["--file", str(f)]).root == f
    for args in [
        ["--https", "off"],
        ["--port", "65536"],
        ["--file", str(tmp_path)],
        ["--dir", ".", "--file", str(f)],
        ["--max-transcodes", "0"],
    ]:
        with pytest.raises(SystemExit):
            options(args)
