import io
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

API = "/api/media/v1"
BRAND = {
    "color": "#559966",
    "font": "智能字体",
    "platform": "Amazon",
    "country": "美国",
    "language": "英语",
    "notes": "背景简洁",
}
HEADER = {"Idempotency-Key": "test-creation"}


@pytest.fixture
def app(tmp_path, monkeypatch):
    for var in ["DATABASE_URL", "REDIS_URL", "CLOUD_KEY", "CLOUD_URL", "IMAGE_MODEL", "TEXT_MODEL"]:
        monkeypatch.delenv("MEDIA_" + var, raising=False)
    monkeypatch.setenv("MEDIA_DATA_DIR", str(tmp_path))
    from app.main import create_app

    return create_app()


def local_client(app):
    return TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 45555))


@pytest.fixture
def api(app):
    with local_client(app) as client:
        yield client


def image_bytes(fmt="PNG", size=(223, 189), color="red"):
    img = Image.new("RGB", size, "white")
    ImageDraw.Draw(img).ellipse((33, 14, 189, 174), fill=color)
    out = io.BytesIO()
    img.save(out, fmt)
    return out.getvalue()


def uploaded(api, color="red"):
    r = api.post(API + "/assets", files={"file": ("商品.png", image_bytes(color=color), "image/png")})
    r.raise_for_status()
    return r.json()


def request_for(asset_id):
    return {
        "asset_ids": [asset_id],
        "model": "local",
        "description": "保温杯 @图1",
        "dimensions": "80 × 125 mm",
        "brand": BRAND,
        "settings": {
            "counts": {"scene": 1},
            "ratio": "1:1",
            "quality": "1K",
            "layouts": {},
            "aplus": {"mode": "new", "types": [], "modules": [], "counts": {}},
        },
    }


def submit(api, body, key="test-creation"):
    r = api.post(API + "/creations", json=body, headers={"Idempotency-Key": key})
    r.raise_for_status()
    return r.json()


def wait_for(api, job):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        job = api.get(API + "/creations/" + job["id"]).json()
        if job["status"] in ("failed", "succeeded"):
            return job
        time.sleep(0.04)
    pytest.fail(f"任务未完成 {job}")


def test_only_local_access_without_account_dependency(app, api):
    remote = TestClient(app, base_url="http://localhost", client=("10.0.0.2", 4242))
    assert remote.get(API + "/assets", headers={"X-User-Id": "local"}).status_code == 403
    assert api.get(API + "/assets", headers={"Host": "other.example"}).status_code == 403
    assert api.get(API + "/assets", headers={"Origin": "http://evil.example"}).status_code == 403
    assert api.get("/openapi.json").json()["paths"][API + "/creations"]["post"]


@pytest.mark.parametrize(
    "fmt,ext,mime",
    [("JPEG", "jpg", "image/jpeg"), ("PNG", "png", "image/png"), ("WEBP", "webp", "image/webp")],
)
def test_file_roundtrip_and_deleted_history(api, fmt, ext, mime):
    raw = image_bytes(fmt)
    a = api.post(API + "/assets", files={"file": (f"../../杯子.{ext}", raw, mime)}).json()
    assert (a["width"], a["height"], a["name"]) == (223, 189, f"杯子.{ext}")
    assert a["url"] == API + f"/assets/{a['id']}/file"
    assert api.get(a["url"]).content == raw
    assert api.get(API + "/assets?q=杯子").json() == {"items": [a], "total": 1}
    path = API + "/assets/" + a["id"]
    assert api.delete(path).is_success
    assert api.get(API + "/assets").json()["total"] == 0
    assert api.get(path).json() == a
    assert api.get(a["url"]).content == raw


@pytest.mark.parametrize(
    "fname,mime,data,status",
    [
        ("x.png", "image/png", b"not a png", 422),
        ("x.png", "image/png", image_bytes("GIF"), 422),
        ("x.png", "image/png", image_bytes("JPEG"), 422),
        ("x.jpg", "image/png", image_bytes("JPEG"), 422),
        ("x.gif", "image/png", image_bytes(), 422),
        ("x.png", "image/png", image_bytes()[:100], 422),
        ("x.png", "image/png", image_bytes(size=(12001, 5)), 422),
        ("x.png", "image/png", b"x" * (10 * 1024 * 1024 + 1), 413),
    ],
    ids=["invalid", "gif", "forged-ext", "forged-mime", "bad-ext", "truncated", "too-wide", "too-large"],
)
def test_reject_images(api, fname, mime, data, status):
    r = api.post(API + "/assets", files={"file": (fname, data, mime)})
    assert r.status_code == status
    assert "detail" in r.json()
    assert api.get(API + "/assets").json()["total"] == 0


def test_offline_assist_uses_images(api):
    caps = api.get(API + "/capabilities").json()
    assert not caps["cloud"] and not caps["ai_write"]
    assert {p["kind"] for p in caps["profiles"]} == {"image", "video"}

    def assist(color):
        return api.post(
            API + "/assist", json={"asset_ids": [uploaded(api, color)["id"]], "description": "原文"}
        ).json()["text"]

    a, b = assist("red"), assist("blue")
    assert a != b and "原文" in a and "@图1" in a and "223" in a
    payload = {"asset_ids": [uploaded(api)["id"]], "description": "原文", "use_cloud": True}
    assert api.post(API + "/assist", json=payload).status_code == 503


@pytest.mark.parametrize("path", ["/styles", "/templates"])
def test_presets_crud_and_favorites(api, path):
    route = API + path
    config = BRAND if path == "/styles" else request_for("a")["settings"]
    body = {"name": "收藏图", "config": config}
    created = api.post(route, json=body).json()
    assert created in api.get(route).json()
    url = route + "/" + created["id"]
    renamed = api.put(url, json={**body, "name": "新品"}).json()
    assert renamed["name"] == "新品" and renamed["config"] == config
    assert api.delete(url).is_success and renamed not in api.get(route).json()
    if path == "/templates":
        official = [p for p in api.get(route).json() if p["official"]]
        assert len(official) >= 3
        preset = route + "/" + official[0]["id"]
        assert api.delete(preset).status_code in (403, 404)
        assert api.patch(preset + "/favorite", json={"favorite": True}).json()["favorite"]
        assert any(t["favorite"] for t in api.get(route).json())


def test_owner_scope_including_outputs_and_zip(api, app):
    a = uploaded(api)
    body = request_for(a["id"])
    job = wait_for(api, submit(api, body))
    preset = api.post(API + "/styles", json={"name": "Alice", "config": BRAND}).json()
    from app.auth import account

    app.dependency_overrides[account] = lambda: "other"
    assert api.get(API + "/styles").json() == []
    assert api.get(API + "/assets", headers={"X-User-Id": "local"}).json()["total"] == 0
    assert api.get(API + "/creations").json()["total"] == 0
    assert api.get(a["url"]).status_code == 404
    assert api.get(job["outputs"][0]["url"]).status_code == 404
    assert api.get(API + "/creations/" + job["id"]).status_code == 404
    assert api.post(API + "/creations", headers=HEADER, json=body).status_code == 404
    assert api.post(API + "/downloads", json={"ids": [job["id"]]}).status_code == 404
    assert api.delete(API + "/assets/" + a["id"]).status_code == 404
    assert api.delete(API + "/styles/" + preset["id"]).status_code == 404


def test_validation(api):
    body = request_for(uploaded(api)["id"])

    def reject(data):
        r = api.post(API + "/creations", headers=HEADER, json=data)
        assert r.status_code == 422 and r.json()["detail"], data

    assert api.post(API + "/creations", json=body).status_code == 422
    for change in (
        {"asset_ids": []},
        {"asset_ids": body["asset_ids"] * 2},
        {"asset_ids": [f"{i:032x}" for i in range(10)]},
        {"description": "字" * 2601},
        {"description": "@图2"},
        {"description": "@已移除"},
        {"owner": "test"},
        {"dimensions": "d" * 201},
        {"brand": {**BRAND, "color": "red"}},
        {"brand": {**BRAND, "notes": "字" * 501}},
        {"model": "unknown"},
    ):
        reject({**body, **change})
    for change in (
        {"counts": {"white": 0}},
        {"counts": {"white": 5}},
        {"counts": {}},
        {"counts": {"bad": 1}},
        {"ratio": "1:2"},
        {"quality": "8K"},
        {"layouts": {"feature": "非法模板"}},
    ):
        reject({**body, "settings": {**body["settings"], **change}})
    for mode, types, modules, counts in (
        ("new", ["normal"], [], {}),
        ("new", ["mobile"], ["产品细节"], {}),
        ("new", ["premium"], ["未定义"], {}),
        ("old", ["premium"], [], {"premium": 1}),
        ("long", ["mobile", "premium"], [], {}),
        ("long", ["normal"], [], {"normal": 5}),
    ):
        ap = {"mode": mode, "types": types, "modules": modules, "counts": counts}
        reject({**body, "settings": {**body["settings"], "aplus": ap}})
    body["settings"]["counts"] = {"size": 1}
    reject({**body, "dimensions": "  "})
    assert api.post(API + "/creations", headers=HEADER, json={**body, "model": "cloud"}).status_code == 503


def test_idempotent_even_with_concurrent_requests(api):
    body = request_for(uploaded(api)["id"])
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = list(pool.map(lambda _: submit(api, body), range(8)))
    assert len({j["id"] for j in jobs}) == 1
    assert api.get(API + "/creations").json()["total"] == 1
    bad = api.post(API + "/creations", headers=HEADER, json={**body, "description": "different"})
    assert bad.status_code == 409
    assert len(wait_for(api, jobs[0])["outputs"]) == 1


def test_actual_files_and_batch_download(api):
    body = request_for(uploaded(api)["id"])
    body["asset_ids"].append(uploaded(api, "blue")["id"])
    kinds = ["white", "scene", "feature", "comparison", "size", "detail"]
    body["settings"]["counts"] = dict.fromkeys(kinds, 1)
    body["settings"]["aplus"].update(types=["normal", "premium", "mobile"], modules=["首屏海报", "产品细节"])
    job = wait_for(api, submit(api, body))
    assert job["status"] == "succeeded" and job["total"] == len(job["outputs"]) == 12
    assert job["config"] == body
    files = {}
    for output in job["outputs"]:
        raw = api.get(output["url"]).content
        with Image.open(io.BytesIO(raw)) as img:
            img.load()
            assert img.size == (output["width"], output["height"])
            if output["kind"] in kinds:
                assert img.size == (1024, 1024)
            else:
                assert (
                    img.size
                    == {"aplus_normal": (970, 600), "aplus_premium": (1464, 600), "aplus_mobile": (600, 450)}[
                        output["kind"]
                    ]
                )
            if output["kind"] == "white":
                assert img.getpixel((0, 0)) == (255, 255, 255)
                assert img.getpixel((512, 512))[0] > 240 and img.getpixel((512, 512))[2] < 20
        files[output["id"]] = raw
    assert len(set(files.values())) == 12
    small = request_for(body["asset_ids"][0])
    small["settings"].update(ratio="4:5", quality="2K")
    second = wait_for(api, submit(api, small, "second"))
    assert second["outputs"][0]["height"] == 2048 and second["outputs"][0]["width"] == 1638
    download = api.post(API + "/downloads", json={"ids": [job["id"], second["id"]]})
    with ZipFile(io.BytesIO(download.content)) as archive:
        assert len(archive.namelist()) == 13
        assert all(".." not in name and not name.startswith("/") for name in archive.namelist())
        assert set(files.values()) <= {archive.read(name) for name in archive.namelist()}


def test_history_survives_restart(app):
    with local_client(app) as api:
        body = request_for(uploaded(api)["id"])
        job = wait_for(api, submit(api, body))
    from app.main import create_app

    with local_client(create_app()) as api:
        dt = datetime.fromisoformat(job["created_at"])
        assert dt.tzinfo
        day = dt.astimezone(timezone(timedelta(hours=8))).date()
        assert api.get(API + f"/creations?q=保温&start={day}&end={day}").json()["items"] == [job]
        assert api.get(API + f"/creations?start={day + timedelta(days=1)}").json()["total"] == 0
        assert submit(api, body) == job
        assert api.get(job["outputs"][0]["url"]).is_success


def test_plan_multiplatform_preview(api, app):
    a = uploaded(api)
    data = {
        "items": [
            {
                "product_version": "cup-001.v3",
                "ordered_assets": [a["id"]],
                "targets": [{"market": "US", "locale": "en-US"}, {"market": "JP", "locale": "ja-JP"}],
            }
        ],
        "brand_version": "studio.v2",
        "template_version": "catalog.v4",
        "image_counts": {"white": 1, "scene": 1, "feature": 1, "comparison": 1, "size": 1, "detail": 1},
        "video": {"variants": 1, "duration_sec": 15, "generated_clip_sec": 5},
        "profiles": ["tt_photo", "ig_carousel", "fb_feed", "tt_video", "ig_reels", "fb_reels"],
        "purpose": "organic_export",
    }
    result = api.post(API + "/plans", json=data).json()
    assert result["images"] == 36 and result["videos"] == 6
    assert result["by_profile"]["tt_video"] == 2 and not result["executable"]
    assert api.get(API + "/creations").json()["total"] == 0
    assert api.post(API + "/plans", json={**data, "profiles": ["fake"]}).status_code == 422
    url = API + "/plans/" + result["plan_id"]
    snapshot = api.get(url).json()
    assert snapshot["hash"] == result["hash"]
    assert snapshot["snapshot"]["input"]["items"][0]["ordered_assets"] == [a["id"]]
    batch = {"plan_id": result["plan_id"], "hash": result["hash"], "price_version": "v1", "budget_minor": 100}
    assert api.post(API + "/batches", json=batch, headers=HEADER).status_code == 501
    assert api.post(API + "/batches", json=batch).status_code == 422
    batch["hash"] = "f" * 64
    assert api.post(API + "/batches", json=batch, headers=HEADER).status_code == 409
    assert api.get(API + "/creations").json()["total"] == 0
    from app.auth import account

    app.dependency_overrides[account] = lambda: "separate"
    assert api.get(url).status_code == 404
    assert api.post(API + "/batches", json=batch, headers=HEADER).status_code == 404


def test_reused_asset_and_layout_variations(api):
    a = uploaded(api)
    api.delete(API + "/assets/" + a["id"])
    body = request_for(a["id"])
    body["settings"].update(counts={"feature": 2}, ratio="9:16")
    variants = set()
    for i, layout in enumerate(["左右分栏", "上下分栏", "局部标注"]):
        body["settings"]["layouts"]["feature"] = layout
        job = wait_for(api, submit(api, body, str(i)))
        assert len(job["outputs"]) == 2
        variants.update(api.get(f["url"]).content for f in job["outputs"])
    assert len(variants) == 6


def test_long_and_legacy_can_be_generated_separately(api):
    body = request_for(uploaded(api)["id"])
    body["settings"]["counts"] = {}
    body["settings"]["aplus"].update(mode="old", types=["normal"], counts={"normal": 1})
    first = wait_for(api, submit(api, body))
    assert [(o["width"], o["height"]) for o in first["outputs"]] == [(970, 600)]
    body["settings"]["aplus"].update(mode="long", types=["premium"], counts={"premium": 2})
    second = wait_for(api, submit(api, body, "long"))
    assert [(o["width"], o["height"]) for o in second["outputs"]] == [(1464, 1800)] * 2


def test_recovery_after_worker_loses_lease(app):
    from app.storage import Job, utcnow

    with local_client(app) as api:
        body = request_for(uploaded(api)["id"])
    store = app.state.store
    with store.session.begin() as db:
        for model in ("local", "cloud"):
            db.add(
                Job(
                    owner="local",
                    key=model,
                    status="running",
                    description="cup",
                    config={**body, "model": model},
                    total=1,
                    fence="stale",
                    available_at=utcnow() - timedelta(hours=1),
                )
            )
    store.engine.dispose()
    with local_client(app) as api:
        jobs = api.get(API + "/creations").json()["items"]
        assert len(jobs) == 2
        by_model = {j["config"]["model"]: wait_for(api, j) for j in jobs}
        assert by_model["local"]["status"] == "succeeded"
        assert by_model["cloud"]["status"] == "failed" and by_model["cloud"]["error"]


def test_cannot_download_unfinished_or_other_job(api):
    a = uploaded(api)
    job = submit(api, request_for(a["id"]))
    resp = api.post(API + "/downloads", json={"ids": [job["id"], "a" * 32]})
    assert resp.status_code == 404
    assert api.post(API + "/downloads", json={"ids": ["../data"]}).status_code == 422


def test_cloud_only_when_selected_and_errors_do_not_leak(app, monkeypatch):
    import base64

    import httpx

    calls = []

    def provider(request):
        calls.append(request)
        if request.url.path == "/v1/chat/completions":
            return httpx.Response(200, json={"choices": [{"message": {"content": "cup"}}]})
        if len(calls) == 2:
            return httpx.Response(
                200, json={"data": [{"b64_json": base64.b64encode(image_bytes()).decode()}]}
            )
        return httpx.Response(500, text="key-would-leak")

    monkeypatch.setenv("MEDIA_CLOUD_URL", "https://provider.invalid/v1")
    monkeypatch.setenv("MEDIA_CLOUD_KEY", "key-would-leak")
    monkeypatch.setenv("MEDIA_IMAGE_MODEL", "edit-model")
    monkeypatch.setenv("MEDIA_TEXT_MODEL", "write-model")
    with local_client(app) as api:
        app.state.cloud.transport = httpx.MockTransport(provider)
        caps = api.get(API + "/capabilities").json()
        assert caps["cloud"] and caps["ai_write"] and "key-would-leak" not in str(caps)
        body = request_for(uploaded(api)["id"])
        assert wait_for(api, submit(api, body))["status"] == "succeeded"
        assert not calls
        payload = {"asset_ids": body["asset_ids"], "description": ""}
        assert "@图1" in api.post(API + "/assist", json=payload).json()["text"]
        assert "@图1" in api.post(API + "/assist", json={**payload, "use_cloud": False}).json()["text"]
        assert api.post(API + "/assist", json={**payload, "use_cloud": "true"}).status_code == 422
        assert not calls
        r = api.post(API + "/assist", json={**payload, "use_cloud": True})
        assert r.json()["text"] == "cup"
        body["model"] = "cloud"
        job = wait_for(api, submit(api, body, "paid"))
        assert job["status"] == "succeeded" and job["outputs"][0]["width"] == 1024
        assert calls[1].url.path == "/v1/images/edits" and b"edit-model" in calls[1].content
        failed = wait_for(api, submit(api, body, "failed"))
        assert failed["status"] == "failed" and "key-would-leak" not in str(failed)
        assert submit(api, body, "failed") == failed
        assert len(calls) == 3


def test_one_photo_detail_variations_are_distinct_and_wording_fits(api):
    body = request_for(uploaded(api)["id"])
    body["settings"].update(counts={"detail": 4, "comparison": 4}, layouts={"comparison": "局部标注"})
    job = wait_for(api, submit(api, body))
    rendered = {api.get(output["url"]).content for output in job["outputs"]}
    assert len(rendered) == 8


def test_portrait_heading_remains_one_line():
    from app.render import letter

    canvas = Image.new("RGB", (576, 1024), "white")
    letter(canvas, "HIGHLIGHTS", (32, 265, 230, 399), "智能字体", single_line=True)
    from PIL import ImageOps

    left, top, right, bottom = ImageOps.invert(canvas).getbbox()
    assert left >= 32 and right <= 230 and 5 <= bottom - top < 36


def test_slender_images_still_produce_output(api):
    raw = io.BytesIO()
    Image.new("RGB", (2, 9000), "red").save(raw, "PNG")
    a = api.post(API + "/assets", files={"file": ("long.png", raw.getvalue(), "image/png")}).json()
    body = request_for(a["id"])
    body["settings"]["counts"] = {"white": 1}
    job = wait_for(api, submit(api, body))
    assert job["status"] == "succeeded"
    with Image.open(io.BytesIO(api.get(job["outputs"][0]["url"]).content)) as image:
        assert image.getchannel("G").getextrema() == (0, 255)


def test_local_references_choose_variants_before_unreferenced_photos(api):
    body = request_for(uploaded(api, "red")["id"])
    body["asset_ids"] += [uploaded(api, c)["id"] for c in ("blue", "yellow", "lime")]
    body["description"] = "主图 @图4，细节 @图4、@图2"
    body["settings"]["counts"] = {"white": 4}
    job = wait_for(api, submit(api, body))
    pixels = []
    for item in job["outputs"]:
        with Image.open(io.BytesIO(api.get(item["url"]).content)) as image:
            pixels.append(image.getpixel((512, 512)))
    assert pixels == [(0, 255, 0), (0, 0, 255), (255, 0, 0), (255, 255, 0)]


def test_widescreen_dimensions_do_not_lose_last_line(api):
    from PIL import ImageChops

    body = request_for(uploaded(api)["id"])
    body["settings"].update(counts={"size": 1}, ratio="21:9")
    results = []
    for digits in ("111", "888"):
        body["dimensions"] = "\n".join([f"尺寸{i}：5cm" for i in range(19)] + [f"尾部{digits}mm"])
        assert len(body["dimensions"]) <= 200
        job = wait_for(api, submit(api, body, digits))
        assert job["status"] == "succeeded"
        results.append(api.get(job["outputs"][0]["url"]).content)
    changed = ImageChops.difference(*(Image.open(io.BytesIO(raw)) for raw in results)).getbbox()
    assert changed and changed[1] >= 320 and changed[3] <= 417


def test_cloud_does_not_discard_paid_outputs_after_a_later_error(app, monkeypatch):
    import base64

    import httpx

    calls = []

    def provider(request):
        calls.append(request.headers["idempotency-key"])
        if len(calls) == 3:
            return httpx.Response(500)
        encoded = base64.b64encode(image_bytes(color="red" if len(calls) == 1 else "blue"))
        return httpx.Response(200, json={"data": [{"b64_json": encoded.decode()}]})

    monkeypatch.setenv("MEDIA_CLOUD_URL", "https://provider.invalid/v1")
    monkeypatch.setenv("MEDIA_CLOUD_KEY", "secret")
    monkeypatch.setenv("MEDIA_IMAGE_MODEL", "edit")
    with local_client(app) as api:
        app.state.cloud.transport = httpx.MockTransport(provider)
        body = request_for(uploaded(api)["id"])
        body["model"] = "cloud"
        body["settings"]["counts"] = {"scene": 3}
        job = wait_for(api, submit(api, body))
        assert job["status"] == "failed" and job["total"] == 3
        assert len(job["outputs"]) == 2
        assert api.post(API + "/downloads", json={"ids": [job["id"]]}).status_code == 409
        assert submit(api, body) == job
        assert len(calls) == len(set(calls)) == 3
    with local_client(app) as api:
        assert api.get(API + "/creations/" + job["id"]).json() == job
        for item, channel in zip(job["outputs"], (0, 2), strict=True):
            with Image.open(io.BytesIO(api.get(item["url"]).content)) as img:
                assert img.getpixel((512, 512))[channel] > 240


def test_local_outputs_remain_atomic_on_failure(api, app):
    body = request_for(uploaded(api)["id"])
    broken_photo = uploaded(api)["id"]
    app.state.store.path(broken_photo).write_bytes(b"corrupted file")
    body["asset_ids"].append(broken_photo)
    body["settings"]["counts"] = {"white": 2}
    job = wait_for(api, submit(api, body))
    assert job["status"] == "failed" and job["outputs"] == []


def test_cloud_slow_stream_under_64kb_is_cancelled(app, monkeypatch):
    import asyncio

    import httpx

    class SlowReply(httpx.AsyncByteStream, httpx.SyncByteStream):
        def __iter__(self):
            yield b'{"choices":[{"message":{"content":"late"}}]}'

        async def __aiter__(self):
            yield b'{"choices":'
            await asyncio.sleep(2)
            yield b'[{"message":{"content":"late"}}]}'

    monkeypatch.setenv("MEDIA_CLOUD_URL", "https://provider.invalid/v1")
    monkeypatch.setenv("MEDIA_CLOUD_KEY", "secret")
    monkeypatch.setenv("MEDIA_TEXT_MODEL", "text")
    with local_client(app) as api:
        cloud = app.state.cloud
        cloud.transport = httpx.MockTransport(lambda _: httpx.Response(200, stream=SlowReply()))
        monkeypatch.setattr(cloud, "text_timeout", 0.15, raising=False)
        payload = {"asset_ids": [uploaded(api)["id"]], "description": "", "use_cloud": True}
        start = time.monotonic()
        response = api.post(API + "/assist", json=payload)
        assert response.status_code == 502 and "超时" in response.json()["detail"]
        assert time.monotonic() - start < 1.5


def test_cloud_rejects_encoded_responses(app, monkeypatch):
    import gzip

    import httpx

    def compressed(request):
        raw = gzip.compress(b'{"choices":[{"message":{"content":"unexpected"}}]}')
        return httpx.Response(200, headers={"Content-Encoding": "gzip"}, content=raw)

    monkeypatch.setenv("MEDIA_CLOUD_URL", "https://provider.invalid/v1")
    monkeypatch.setenv("MEDIA_CLOUD_KEY", "secret")
    monkeypatch.setenv("MEDIA_TEXT_MODEL", "text")
    with local_client(app) as api:
        app.state.cloud.transport = httpx.MockTransport(compressed)
        payload = {"asset_ids": [uploaded(api)["id"]], "description": "", "use_cloud": True}
        assert api.post(API + "/assist", json=payload).status_code == 502


def test_no_metadata_or_pixels_leak_on_bad_payload(api):
    r = api.post(API + "/creations", json={"private": "do not echo"}, headers=HEADER)
    assert r.status_code == 422 and "do not echo" not in r.text
    r = api.post(API + "/assets", content=b"too large", headers={"Content-Length": str(100 * 1024**2)})
    assert r.status_code == 413


def test_openapi_describes_creation_and_download_responses(api):
    doc = api.get("/openapi.json").json()
    submit_body = doc["paths"][API + "/creations"]["post"]["responses"]["200"]["content"]
    model = submit_body["application/json"]["schema"]["$ref"].split("/")[-1]
    properties = doc["components"]["schemas"][model]["properties"]
    assert {"id", "config", "outputs", "total", "status", "error", "created_at"} <= set(properties)
    assert "application/zip" in doc["paths"][API + "/downloads"]["post"]["responses"]["200"]["content"]


def test_image_limit_pixels_and_nine_items(api):
    import struct
    from zlib import crc32

    raw = bytearray(image_bytes())
    raw[16:24] = struct.pack(">II", 5000, 5001)
    raw[29:33] = struct.pack(">I", crc32(raw[12:29]))
    r = api.post(API + "/assets", files={"file": ("huge.png", bytes(raw), "image/png")})
    assert r.status_code == 422 and "2500" in r.json()["detail"]
    body = request_for(uploaded(api)["id"])
    body["asset_ids"].extend(uploaded(api)["id"] for _ in range(8))
    body["description"] = "@图9"
    body["settings"].update(quality="4K", ratio="16:9")
    job = wait_for(api, submit(api, body))
    assert job["config"]["asset_ids"] == body["asset_ids"]
    assert (job["outputs"][0]["width"], job["outputs"][0]["height"]) == (4096, 2304)


def test_exact_china_day_limits_and_empty_pages(api, app):
    from app.storage import Job

    body = request_for(uploaded(api)["id"])
    with app.state.store.session.begin() as db:
        for hour in (15, 16):
            db.add(
                Job(
                    owner="local",
                    key=f"hour{hour}",
                    status="failed",
                    description="cup",
                    config=body,
                    total=1,
                    created_at=datetime(2026, 10, 6, hour, 0),
                )
            )
    day = api.get(API + "/creations?start=2026-10-07&end=2026-10-07").json()
    assert day["total"] == 1 and "T16:00" in day["items"][0]["created_at"]
    assert api.get(API + "/creations?offset=2").json() == {"items": [], "total": 2}
    assert api.get(API + "/creations?start=2026-10-07&end=2026-10-06").status_code == 422
