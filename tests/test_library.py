from fastapi.testclient import TestClient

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
