from fastapi.testclient import TestClient

from lansync.library import Library
from lansync.server import create_app


def test_library(movie, tmp_path):
    (tmp_path / "-試験 #10.mp4").touch()
    (tmp_path / "escape.mp4").symlink_to(movie)
    with TestClient(create_app(tmp_path)) as c:
        a, _b = c.get("/api/library").json()
        assert a["name"] == movie.name
        assert c.get("/api/info/" + a["id"]).json()["width"] == 320
        assert c.get("/api/thumb/" + a["id"]).content.startswith(b"\xff\xd8")
        movie.write_bytes(b"bad")
        assert c.get("/api/info/" + a["id"]).status_code == 404
        assert c.get("/api/library?rescan=true").json()[0]["id"] != a["id"]


def test_growing_video_waits_for_stable_signature(tmp_path):
    library = Library(tmp_path)
    video = tmp_path / "Incoming.mp4"
    for data in (b"part", b"complete"):
        video.write_bytes(data)
        library.replace(library.discover(), automatic=True)
        assert not library.items
    library.replace(library.discover(), automatic=True)
    (item,) = library.listing()
    assert item["size"] == len(b"complete")
    video.unlink()
    library.replace(library.discover(), automatic=True)
    assert not library.items
