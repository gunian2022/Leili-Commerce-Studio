"""Serve only built Vue files on the same loopback port as the API."""

import json
from pathlib import Path

from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .main import create_app

DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def standalone(dist: Path = DIST):
    app = create_app()

    @app.get("/", include_in_schema=False)
    @app.get("/create/product-image-set", include_in_schema=False)
    @app.get("/resources", include_in_schema=False)
    @app.get("/models", include_in_schema=False)
    @app.get("/batches", include_in_schema=False)
    @app.get("/my-creations", include_in_schema=False)
    def studio():
        return FileResponse(dist / "index.html")

    # Register only known Vue locations. Never serve the HTML shell for API/file errors.
    catalog = json.loads((DIST.parent / "src/catalog.json").read_text(encoding="utf8"))
    known = {route.path for route in app.routes if hasattr(route, "path")}
    for item in catalog:
        if item["path"] not in known:
            app.add_api_route(
                item["path"], studio, methods=["GET"], include_in_schema=False
            )

    @app.get("/fashion.png", include_in_schema=False)
    def fashion():
        return FileResponse(dist / "fashion.png")

    @app.get("/mark.svg", include_in_schema=False)
    def mark():
        return FileResponse(dist / "mark.svg", media_type="image/svg+xml")

    @app.get("/showcase.png", include_in_schema=False)
    def showcase():
        return FileResponse(dist / "showcase.png")

    @app.get("/collection.png", include_in_schema=False)
    def collection():
        return FileResponse(dist / "collection.png")

    app.mount("/assets", StaticFiles(directory=dist / "assets"), name="frontend")
    return app
