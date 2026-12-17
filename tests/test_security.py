from fastapi.testclient import TestClient

from lansync.hardware.selector import Plan
from lansync.library import Library
from lansync.server import create_app
from lansync.transcoding import command


def test_scope(tmp_path, movie):
    root = tmp_path / "library"
    root.mkdir()
    f = root / "$(touch danger) <script>.mp4"
    f.write_bytes(movie.read_bytes())
    (root / "outside.mp4").symlink_to(movie)
    with TestClient(create_app(root)) as c:
        (only,) = c.get("/api/library").json()
        key = only["id"]
        assert c.get("/api/info/" + key).status_code == 200
        args = command(c.app.state.library.get(key), "encode", -1, -1, 0, 1, Plan())
        assert args[args.index("-i") + 1] == f
        assert args[args.index("-protocol_whitelist") + 1] == "file"
        f.rename(root / "renamed.mp4")
        f.symlink_to(movie)
        for path in [key, "%2E%2E%2Foutside.mp4", "%2Fetc%2Fpasswd"]:
            assert c.get("/media/" + path).status_code == 404
        assert len(Library(movie).items) == 1


def test_large_file(tmp_path):
    f = tmp_path / "sparse.mp4"
    with f.open("wb") as stream:
        stream.seek(11 << 30)
        stream.write(b"end")
    with TestClient(create_app(f)) as c:
        key = c.get("/api/library").json()[0]["id"]
        r = c.get("/media/" + key, headers={"Range": "bytes=-3"})
        assert r.status_code == 206 and r.content == b"end"
