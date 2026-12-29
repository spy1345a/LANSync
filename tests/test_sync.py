import asyncio

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocket, WebSocketDisconnect

from lansync.server import create_app
from lansync.sync import Session


def test_failed_socket_write_releases_buffering_viewer():
    async def exercise():
        session = Session(None)
        session.media = "movie"
        session.playing = True
        session.duration = 100
        events = asyncio.Queue()
        events.put_nowait({"type": "websocket.connect"})

        async def send(event):
            if event["type"] != "websocket.send":
                return
            if session.stalls:
                raise OSError("connection lost")
            events.put_nowait(
                {"type": "websocket.receive", "text": '{"op":"buffer","media":"movie"}'}
            )

        ws = WebSocket(
            {
                "type": "websocket",
                "scheme": "ws",
                "path": "/ws",
                "query_string": b"",
                "headers": [
                    (b"host", b"testserver"),
                    (b"origin", b"http://testserver"),
                ],
            },
            events.get,
            send,
        )
        await asyncio.wait_for(session.socket(ws), timeout=2)
        assert not session.clients and not session.stalls
        assert session.position(session.at + 1) == pytest.approx(session.base + 1)

    asyncio.run(exercise())


def test_serialized_controls_and_stale_revisions():
    session = Session(None)
    session.media = "same"
    session.duration = 100
    session.selected_at = session.rev = 5

    def control(who, op, value=None, revision=5):
        session.command(
            who, {"op": op, "value": value, "media": "same", "revision": revision}
        )

    control(1, "play")
    control(2, "pause")
    control(2, "seek", 22)
    control(1, "seek", 4, revision=3)
    control(2, "seek", float("nan"))
    assert not session.playing and session.rev == 8 and session.base == 22
    control(1, "play")
    control(2, "buffer")
    assert not session.stalls  # Delayed report from before the seek.
    control(2, "buffer", revision=session.rev)
    control(1, "buffer", revision=session.rev)
    assert session.stalls[1] == session.stalls[2]
    session.ready(1)
    assert session.position(session.at + 5) == session.base
    session.ready(2)
    assert session.position(session.at + 5) == pytest.approx(session.base + 5)
    control(3, "buffer", revision=session.rev)
    assert not session.stalls


def test_reconnect_replaces_stalled_socket(tmp_path):
    app = create_app(tmp_path)
    session = app.state.session
    session.media = "movie"
    session.playing = True
    session.duration = 100
    with TestClient(app) as client:

        def join():
            return client.websocket_connect(
                "/ws?tab=one", headers={"origin": "http://testserver"}
            )

        with join() as old:
            old.receive_json()
            old.send_json({"op": "buffer", "media": "movie"})
            assert old.receive_json()["buffering"]
            with join() as new:
                state = new.receive_json()
                assert state["viewers"] == 1 and not state["buffering"]
                with pytest.raises(WebSocketDisconnect) as exc:
                    old.receive_json()
                assert exc.value.code == 4001
                new.send_json({"op": "pause", "media": "movie"})
                assert not new.receive_json()["playing"]
                new.send_text("broken")
                with pytest.raises(WebSocketDisconnect):
                    new.receive_json()
        assert not session.clients and not session.tabs


def test_control(movie):
    with TestClient(create_app(movie)) as c:
        key = c.get("/api/library").json()[0]["id"]
        c.get("/api/info/" + key)

        def join():
            return c.websocket_connect("/ws", headers={"origin": "http://testserver"})

        with (
            pytest.raises(WebSocketDisconnect),
            c.websocket_connect("/ws", headers={"origin": "https://other"}),
        ):
            pass
        with join() as a, join() as b:
            a.receive_json()
            assert a.receive_json()["viewers"] == 2
            b.receive_json()

            def broadcast():
                state = b.receive_json()
                assert a.receive_json() == state
                return state

            a.send_json({"op": "select", "value": key})
            assert broadcast()["playing"]
            b.send_json({"op": "buffer", "media": key})
            assert broadcast()["buffering"]
            b.send_json({"op": "ready", "media": key})
            assert not broadcast()["buffering"]
            a.send_json({"op": "seek", "value": 7, "media": key})
            assert broadcast()["position"] >= 7

            # Wait for both server close frames before TestClient cancels its tasks.
            for client, invalid in ((b, "broken"), (a, "[]")):
                client.send_text(invalid)
                with pytest.raises(WebSocketDisconnect) as exc:
                    client.receive_json()
                assert exc.value.code == 1008
                if client is b:
                    assert a.receive_json()["viewers"] == 1
