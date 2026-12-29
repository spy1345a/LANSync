import asyncio
import json
import math
import time

from fastapi import HTTPException, WebSocket, WebSocketDisconnect

VIEWER_TIMEOUT = 10
EMPTY_ROOM_GRACE = 15
MAX_GROUP_PAUSE = 4


class Session:
    """All mutations run without await on the ASGI event loop."""

    def __init__(self, lib):
        self.lib = lib
        self.media = None
        self.duration = self.base = 0
        self.at = time.monotonic()
        self.speed = 1
        self.playing = False
        self.rev = self.counter = 0
        self.library_revision = 0
        self.clients = {}
        self.tabs = {}
        self.stalls = {}
        self.resume_after = 0
        self.timed_out = set()
        self.selected_at = 0
        self.seek_revision = 0
        self.empty_since = None

    def position(self, now):
        advance = (
            (now - self.at) * self.speed if self.playing and not self.stalls else 0
        )
        return min(self.duration, self.base + advance)

    def state(self):
        now = time.monotonic()
        return {
            "media": self.media,
            "position": self.position(now),
            "playing": self.playing,
            "speed": self.speed,
            "at": now,
            "revision": self.rev,
            "seekRevision": self.seek_revision,
            "libraryRevision": self.library_revision,
            "viewers": len(self.clients),
            "buffering": list(self.stalls),
        }

    def freeze(self):
        now = time.monotonic()
        self.base = self.position(now)
        self.at = now

    def broadcast(self):
        self.rev += 1
        state = self.state()
        for queue in self.clients.values():
            if queue.full():
                queue.get_nowait()
            queue.put_nowait(state)

    def release(self, who):
        self.timed_out.discard(who)
        if who in self.stalls:
            self.freeze()
            del self.stalls[who]
            if not self.stalls:
                self.resume_after = self.at + 10
            return True
        return False

    def ready(self, who):
        if self.release(who):
            self.broadcast()

    async def tick(self):
        while True:
            await asyncio.sleep(0.5)
            now = time.monotonic()
            if (
                self.empty_since is not None
                and now - self.empty_since >= EMPTY_ROOM_GRACE
            ):
                self.empty_since = None
                self.media = None
                self.playing = False
                self.duration = self.base = 0
                self.speed = 1
            for who, until in list(self.stalls.items()):
                if now >= until:
                    self.ready(who)
                    self.timed_out.add(who)
            if self.playing and self.position(now) >= self.duration:
                self.freeze()
                self.playing = False
                self.broadcast()

    def command(self, who, msg):
        op = msg.get("op")
        value = msg.get("value")
        if op == "select" and isinstance(value, str):
            m = self.lib.get(value)
            if not m.meta.get("duration"):
                return
            self.media = value
            self.duration = m.meta["duration"]
            self.base = 0
            self.at = time.monotonic()
            self.playing = True
            self.stalls.clear()
            self.timed_out.clear()
            self.resume_after = 0
            self.selected_at = self.rev + 1
        elif (
            not self.media
            or msg.get("media") != self.media
            or type(msg.get("revision", self.rev)) is not int
            or msg.get("revision", self.rev) < self.selected_at
        ):
            return
        elif op == "ready":
            return self.ready(who)
        elif (
            op == "buffer"
            and self.playing
            and who not in self.stalls
            and who not in self.timed_out
            and msg.get("revision", self.rev) >= self.seek_revision
            and self.resume_after < time.monotonic()
        ):
            self.freeze()
            # All viewers share one deadline. Late reports cannot extend it.
            self.stalls[who] = min(
                self.stalls.values(), default=self.at + MAX_GROUP_PAUSE
            )
        elif op in ("play", "pause"):
            self.freeze()
            self.playing = op == "play"
            if not self.playing:
                self.stalls.clear()
            elif self.base >= self.duration:
                self.base = 0
        elif (
            op in ("speed", "seek")
            and type(value) in (float, int)
            and 0 <= value <= 1e8
            and math.isfinite(value)
        ):
            self.freeze()
            if op == "seek":
                self.base = min(value, self.duration)
                self.stalls.clear()
                self.seek_revision = self.rev + 1
            elif value in (0.5, 0.75, 1, 1.25, 1.5, 2):
                self.speed = value
            else:
                return
        else:
            return
        self.broadcast()

    async def socket(self, ws: WebSocket):
        scheme = "https" if ws.url.scheme == "wss" else "http"
        if ws.headers.get("origin") != f"{scheme}://{ws.headers.get('host')}":
            await ws.close(code=1008)
            return
        await ws.accept()
        self.empty_since = None
        tab = ws.query_params.get("tab")
        if tab and len(tab) > 64:
            tab = None
        self.counter += 1
        who = self.counter
        if tab:
            old = self.tabs.get(tab)
            if old is not None:
                previous = self.clients.pop(old)
                self.release(old)
                while not previous.empty():
                    previous.get_nowait()
                previous.put_nowait(None)
            self.tabs[tab] = who
        out = self.clients[who] = asyncio.Queue(12)
        self.broadcast()

        async def send():
            while (message := await out.get()) is not None:
                await asyncio.wait_for(ws.send_json(message), 5)

        async def receive():
            while True:
                event = await asyncio.wait_for(ws.receive(), VIEWER_TIMEOUT)
                if who not in self.clients or event["type"] == "websocket.disconnect":
                    break
                raw = event.get("text", "")
                if not raw or len(raw) > 2048:
                    break
                msg = json.loads(raw)
                if not isinstance(msg, dict):
                    break
                if msg.get("op") == "ping":
                    stamp = msg.get("value")
                    if (
                        type(stamp) in (float, int)
                        and 0 <= stamp < 1e13
                        and not out.full()
                    ):
                        out.put_nowait(
                            {"pong": stamp, "now": time.monotonic(), "who": who}
                        )
                else:
                    self.command(who, msg)

        # A failed write must release the viewer's stall even if receive hangs.
        tasks = [asyncio.create_task(send()), asyncio.create_task(receive())]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except (
            WebSocketDisconnect,
            OSError,
            TimeoutError,
            ValueError,
            RecursionError,
            HTTPException,
        ):
            pass
        finally:
            replaced = who not in self.clients
            if not replaced:
                del self.clients[who]
                if tab:
                    del self.tabs[tab]
                self.release(who)
                if not self.clients:
                    self.empty_since = time.monotonic()
                self.broadcast()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if ws.client_state.name == ws.application_state.name == "CONNECTED":
                await ws.close(code=4001 if replaced else 1008)
