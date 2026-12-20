import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import subtitles
from .hardware.capabilities import Hardware
from .library import Library
from .pipeline import Manager
from .process import MediaError
from .streaming import routes
from .sync import Session

STATIC = Path(__file__).parent / "static"


def create_app(root, hw=None, limit=2):
    @asynccontextmanager
    async def lifespan(app):
        tasks = [asyncio.create_task(session.tick())]
        if not lib.single:
            tasks.append(asyncio.create_task(watch()))
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            await manager.close()
            await asyncio.gather(*tasks, return_exceptions=True)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=STATIC))
    lib = app.state.library = Library(root)
    manager = app.state.manager = Manager(hw or Hardware(), limit)
    app.include_router(routes(lib, manager))
    app.include_router(subtitles.routes(lib))
    session = app.state.session = Session(lib)
    app.websocket("/ws")(session.socket)
    refresh = asyncio.Lock()

    async def refresh_library(*, automatic=False):
        async with refresh:
            items = await asyncio.to_thread(lib.discover)
            previous = lib.items.keys()
            lib.replace(items, automatic=automatic)
            if previous != lib.items.keys():
                session.library_revision += 1
                session.broadcast()

    async def watch():
        while True:
            await asyncio.sleep(2)
            try:
                await refresh_library(automatic=True)
            except OSError:
                logging.getLogger(__name__).exception("Could not scan media folder")

    @app.exception_handler(MediaError)
    async def failure(request, exc):
        logging.getLogger(__name__).warning(
            "Processing failed for %s: %s", request.url.path, exc
        )
        return JSONResponse({"detail": "Cannot process media; check server log"}, 422)

    @app.get("/api/library")
    async def listing(rescan: bool = False):
        if rescan:
            await refresh_library()
        return lib.listing()

    @app.get("/api/info/{key}")
    async def info(key: str):
        return await lib.metadata(key)

    @app.get("/api/thumb/{key}")
    async def thumb(key: str):
        m = await lib.metadata(key)
        args = []
        if hw and m["width"] >= 2560:
            for d in hw.devices:
                if m["codec"] in d.decode:
                    args = d.init() + d.decoder(m["codec"])
                    break
        return Response(
            await lib.thumbnail(key, args),
            media_type="image/jpeg",
            headers={"Cache-Control": "private, max-age=3600"},
        )

    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.api_route("/media/{key}", methods=["GET", "HEAD"])
    def direct(key: str):
        path = lib.get(key).path
        return FileResponse(
            path,
            media_type={".m4v": "video/mp4", ".mov": "video/mp4"}.get(
                path.suffix.lower()
            ),
            headers={"X-Content-Type-Options": "nosniff"},
        )

    return app
