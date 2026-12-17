from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from . import (
    assets,
    batches,
    creations,
    dispatch,
    film,
    imports,
    intel,
    ops,
    plans,
    presets,
    providers,
    visual,
)
from .cloud import Cloud
from .production import ProductionQueue
from .queueing import Queue
from .storage import API, Store


class RequestLimit:
    """Bound multipart and JSON bodies before parsers buffer them, including chunked requests."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        limit = assets.MAX_BYTES + 256 * 1024
        too_big = "请求过大，单张图片最多 10 MB"
        if scope["path"] == API + "/films/upload" and scope["method"] == "POST":
            limit = 101 * 1024**2
            too_big = "视频上传请求超过限制，文件最多 100 MiB"
        declared = headers.get(b"content-length", b"0")
        if not declared.isdigit() or len(declared) > 12 or int(declared) > limit:
            return await JSONResponse({"detail": too_big}, 413)(scope, receive, send)

        async def read():
            nonlocal limit
            event = await receive()
            limit -= len(event.get("body", b""))
            if limit < 0:
                raise HTTPException(413, too_big)
            return event

        await self.app(scope, read, send)


@asynccontextmanager
async def lifespan(app: FastAPI):
    store = Store()
    store.initialize()
    app.state.store = store
    app.state.cloud = Cloud()
    queue = Queue(store, app.state.cloud)
    app.state.queue = queue
    queue.start()
    app.state.production = ProductionQueue(store, app.state.cloud)
    app.state.production.thread.start()
    app.state.visual = visual.VisualQueue(store, app.state.cloud)
    app.state.film = film.FilmQueue(store)
    try:
        yield
    finally:
        app.state.visual.close()
        app.state.film.close()
        app.state.production.close()
        queue.close()
        store.engine.dispose()


def create_app() -> FastAPI:
    app = FastAPI(title="磊励创作", lifespan=lifespan)
    app.add_middleware(RequestLimit)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError):
        first = error.errors()[0]
        # Never reflect user-provided bodies, binary data or account fields back in errors.
        reason = "请求参数无效，请检查必填项、选项及长度限制"
        if first["type"] == "value_error":
            reason = first["msg"].removeprefix("Value error, ")
        if first["loc"] and first["loc"][0] == "header":
            reason = "请提供有效的 Idempotency-Key 请求头"
        return JSONResponse({"detail": reason}, 422)

    @app.middleware("http")
    async def media_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "private, no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    app.include_router(assets.router, prefix=API)
    app.include_router(dispatch.router, prefix=API)
    app.include_router(presets.router, prefix=API)
    app.include_router(creations.router, prefix=API)
    app.include_router(plans.router, prefix=API)
    app.include_router(providers.router, prefix=API)
    app.include_router(imports.router, prefix=API)
    app.include_router(batches.router, prefix=API)
    app.include_router(ops.router, prefix=API)
    app.include_router(visual.router, prefix=API)
    app.include_router(film.router, prefix=API)
    app.include_router(intel.router, prefix=API)
    return app


app = create_app()
