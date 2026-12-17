from fastapi.testclient import TestClient

from lansync.server import create_app


def test_range(movie):
    with TestClient(create_app(movie)) as c:
        url = "/media/" + c.get("/api/library").json()[0]["id"]
        r = c.get(url, headers={"Range": "bytes=1-18"})
        assert r.status_code == 206 and r.content == movie.read_bytes()[1:19]
        assert c.get(url, headers={"Range": "bytes=9999999999-"}).status_code == 416
        assert c.get("/media/invalid").status_code == 404
