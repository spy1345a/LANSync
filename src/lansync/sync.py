import asyncio
import json
import math
import time

from fastapi import HTTPException, WebSocket, WebSocketDisconnect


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
        self.stalls = {}
        self.cooldown = {}
        self.timed_out = set()
        self.selected_at = 0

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

    def ready(self, who):
        self.timed_out.discard(who)
        if who in self.stalls:
            self.freeze()
            del self.stalls[who]
            self.cooldown[who] = time.monotonic() + 10
            self.broadcast()

    async def tick(self):
        while True:
            await asyncio.sleep(0.5)
            now = time.monotonic()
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
            and self.cooldown.get(who, 0) < time.monotonic()
        ):
            self.freeze()
            self.stalls[who] = self.at + 12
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
        self.counter += 1
        who = self.counter
        out = self.clients[who] = asyncio.Queue(12)
        self.broadcast()

        async def send():
            while True:
                await asyncio.wait_for(ws.send_json(await out.get()), 5)

        writer = asyncio.create_task(send())
        try:
            while not writer.done():
                event = await asyncio.wait_for(ws.receive(), 25)
                if event["type"] == "websocket.disconnect":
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
        except (
            WebSocketDisconnect,
            TimeoutError,
            ValueError,
            RecursionError,
            HTTPException,
        ):
            pass
        finally:
            del self.clients[who]
            self.ready(who)
            self.cooldown.pop(who, None)
            self.broadcast()
            writer.cancel()
            await asyncio.gather(writer, return_exceptions=True)
            if ws.client_state.name == "CONNECTED":
                await ws.close(code=1008)
