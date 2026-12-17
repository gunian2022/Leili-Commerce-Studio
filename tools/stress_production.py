"""Loopback-only phase 4 acceptance benchmark. Real HTTP/SQLite/files with fake providers."""

import argparse
import asyncio
import base64
import io
import json
import math
import os
import socket
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx
import uvicorn
from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))


def stats(values):
    data = sorted(values)
    return {
        f"p{n}_ms": round(data[math.ceil(len(data) * n / 100) - 1] * 1000, 1)
        for n in (50, 95, 99)
    }


def sample():
    raw = io.BytesIO()
    pic = Image.new("RGB", (540, 540), "white")
    ImageDraw.Draw(pic).rounded_rectangle([100, 100, 400, 420], 40, fill="#ff762e")
    pic.save(raw, "PNG")
    return raw.getvalue()


class Gateway:
    def __init__(self, photo, delay):
        self.b64 = base64.b64encode(photo).decode()
        self.delay = delay
        self.lock = threading.Lock()
        self.active = self.peak = self.primary = self.limited = self.backup = 0

    async def send(self, req):
        primary = req.url.host == "api.openai.com"
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
            if primary:
                self.primary += 1
                fail = self.primary % 10 == 0
                self.limited += int(fail)
            else:
                fail = False
                self.backup += 1
        try:
            await asyncio.sleep(self.delay)
            if fail:
                return httpx.Response(429, headers={"Retry-After": "0"})
            if primary:
                return httpx.Response(200, json={"data": [{"b64_json": self.b64}]})
            part = {"inlineData": {"data": self.b64}}
            return httpx.Response(
                200, json={"candidates": [{"content": {"parts": [part]}}]}
            )
        finally:
            with self.lock:
                self.active -= 1


def exercise(api, opts, photo, gateway):
    from app.film_encode import inspect_clip
    from app.storage import Store

    def request(method, url, **kwargs):
        res = api.request(method, url, **kwargs)
        res.raise_for_status()
        return res.json()

    pid = request("POST", "/assets", files={"file": ("test.png", photo, "image/png")})[
        "id"
    ]
    models = []
    for name, kind, base, model in [
        ("主图", "openai", "https://api.openai.com/v1", "gpt-image-2"),
        (
            "备用",
            "gemini",
            "https://generativelanguage.googleapis.com/v1beta",
            "gemini-3.1-flash-image",
        ),
    ]:
        models.append(
            request(
                "POST",
                "/providers",
                json={
                    "name": name,
                    "kind": kind,
                    "model": model,
                    "base_url": base,
                    "api_key": "synthetic-only-unused",
                },
            )["id"]
        )
    policy = request("GET", "/dispatch")["policy"]
    policy.update(
        workers=opts.workers,
        cloud_limit=min(8, opts.workers),
        retries=1,
        daily_minor=opts.count * 10,
        routes=[
            {
                "provider_id": pid_,
                "kind": "image",
                "price_minor": 10,
                "fallback_ids": models[index + 1 :],
            }
            for index, pid_ in enumerate(models)
        ],
    )
    request("PUT", "/dispatch", json=policy)

    def data(n, video=False):
        body = {
            "items": [
                {
                    "product_version": f"TEST-{i:05}",
                    "name": "Sample",
                    "facts": "Orange",
                    "ordered_assets": [pid],
                    "targets": [{"market": "US", "locale": "en-US"}],
                }
                for i in range(n)
            ],
            "brand_version": "test",
            "template_version": "test",
            "purpose": "organic_export",
            "profiles": ["tt_video"] if video else ["fb_feed"],
            "image_counts": {} if video else {"scene": 1},
            "production": {
                "model": "local" if video else "cloud",
                "provider_id": None if video else models[0],
                "brand": {
                    "color": "auto",
                    "font": "现代黑体",
                    "country": "US",
                    "platform": "Facebook",
                    "language": "英语",
                    "notes": "",
                },
            },
        }
        if video:
            body["video"] = {"duration_sec": 15, "variants": 1, "generated_clip_sec": 0}
        return body

    def preview(body):
        return request("POST", "/plans", json=body)

    begin = time.perf_counter()
    big = data(5000)
    big["production"].update(model="local", provider_id=None)
    big["profiles"] = ["tt_photo", "ig_carousel", "fb_feed"]
    large = preview(big)
    assert (
        large["sku_count"] == 5000 and large["images"] == 15000 and large["executable"]
    )
    result = {"preview_5000_s": round(time.perf_counter() - begin, 3)}
    print("5000 SKU preview", result, flush=True)
    plan = preview(data(opts.count))
    assert plan["executable"] and plan["cloud_calls"] == opts.count

    def launch(q):
        t = time.perf_counter()
        out = request(
            "POST",
            "/batches",
            headers={"Idempotency-Key": "stress-" + q["plan_id"]},
            json={
                "plan_id": q["plan_id"],
                "hash": q["hash"],
                "confirm": True,
                "confirmed_calls": q["cloud_calls"],
            },
        )
        return out["id"], time.perf_counter() - t

    def monitor(bid, total):
        t = time.perf_counter()
        timings = []
        while time.perf_counter() - t < 900:
            lap = time.perf_counter()
            b = request("GET", "/batches/" + bid)
            timings.append(time.perf_counter() - lap)
            if b["status"] not in ("queued", "running"):
                assert (
                    b["status"] == "succeeded"
                    and b["completed"] == total
                    and not b["failed"]
                ), b
                return stats(timings)
            time.sleep(0.25)
        raise TimeoutError("No terminal state after 900s")

    def files(bid, total):
        rows = []
        for i in range(0, total, 100):
            rows.extend(
                request("GET", f"/batches/{bid}/files?limit=100&offset={i}")["items"]
            )
        assert (
            len(rows)
            == len({x["id"] for x in rows})
            == len({x["sku"] for x in rows})
            == total
        )
        return rows

    begin = time.perf_counter()
    with ThreadPoolExecutor(opts.clients) as pool:
        responses = list(pool.map(launch, [plan] * opts.burst))
    bids = {x[0] for x in responses}
    assert len(bids) == 1
    bid = bids.pop()
    result.update(submit=stats([x[1] for x in responses]), batches=1)
    print("Concurrent submission", result["submit"], flush=True)
    result["poll"] = monitor(bid, opts.count)
    elapsed = time.perf_counter() - begin
    result.update(
        image_seconds=round(elapsed, 3),
        images_per_second=round(opts.count / elapsed, 3),
    )
    # Verify each actual exported file through HTTP, including its pixel data.
    for row in files(bid, opts.count):
        response = api.get(row["url"].split("/api/media/v1")[1])
        response.raise_for_status()
        with Image.open(io.BytesIO(response.content)) as im:
            assert im.size == (1080, 1080) and im.format == "JPEG"
            im.load()
    metrics = request("GET", "/dispatch")["metrics"]
    assert gateway.primary == opts.count and gateway.peak <= min(opts.workers, 8)
    assert gateway.backup == gateway.limited == opts.count // 10 == metrics["switched"]
    assert metrics["held_minor"] == metrics["active_cloud"] == metrics["unpriced"] == 0
    assert metrics["charged_minor"] == 10 * opts.count
    assert not preview(data(1))["executable"]
    result.update(
        peak_cloud=gateway.peak,
        verified_images=opts.count,
        forced_429=gateway.limited,
        switched=gateway.backup,
        charged_minor=metrics["charged_minor"],
        budget_denied=True,
    )
    print("Images verified", result, flush=True)
    if opts.videos:
        q = preview(data(opts.videos, True))
        begin = time.perf_counter()
        vid, _ = launch(q)
        monitor(vid, opts.videos)
        result.update(video_seconds=round(time.perf_counter() - begin, 3))
        store = Store()
        try:
            for row in files(vid, opts.videos):
                meta = inspect_clip(store.existing(row["id"]), ".mp4")
                assert (meta["width"], meta["height"]) == (1080, 1920) and abs(
                    meta["seconds"] - 15
                ) < 0.1
        finally:
            store.engine.dispose()
        result["verified_videos"] = opts.videos
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--count", type=int, default=200)
    parser.add_argument("--clients", type=int, default=24)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--burst", type=int, default=64)
    parser.add_argument("--videos", type=int, default=2)
    parser.add_argument("--latency-ms", type=int, default=100)
    opts = parser.parse_args()
    if not (
        1 <= opts.workers <= 16
        and 1 <= opts.count <= 5000
        and 1 <= opts.clients <= 64
        and 1 <= opts.burst <= 512
        and 0 <= opts.videos <= 20
        and 0 <= opts.latency_ms <= 2000
    ):
        parser.error("benchmark size outside supported range")
    if not __debug__:
        parser.error("assertions are required")
    for key in list(os.environ):
        if key.startswith("MEDIA_"):
            os.environ.pop(key)
    with (
        tempfile.TemporaryDirectory(prefix="leili-stress-") as tmp,
        socket.socket() as sock,
    ):
        os.environ.update(MEDIA_DATA_DIR=tmp, MEDIA_BATCH_WORKERS=str(opts.workers))
        from app.main import create_app
        from app.providers import PublicTransport

        async def disabled(*args, **kwargs):
            raise RuntimeError("public provider transport disabled")

        PublicTransport.handle_async_request = disabled
        app = create_app()
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(
            uvicorn.Config(app, access_log=False, log_level="error", ws="none")
        )
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]})
        thread.start()
        try:
            until = time.perf_counter() + 30
            while not server.started:
                if not thread.is_alive() or time.perf_counter() > until:
                    raise RuntimeError("server startup failed")
                time.sleep(0.05)
            photo = sample()
            gateway = Gateway(photo, opts.latency_ms / 1000)
            app.state.store.provider_transport = httpx.MockTransport(gateway.send)
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}/api/media/v1",
                timeout=90,
                trust_env=False,
            ) as api:
                results = exercise(api, opts, photo, gateway)
        finally:
            server.should_exit = True
            thread.join()
        print(json.dumps({"settings": vars(opts), "results": results}, indent=2))


if __name__ == "__main__":
    main()
