import base64
import io
import time
from zipfile import ZipFile

import httpx
import pytest
from PIL import Image
from test_providers import OPENAI, SECRET, create
from test_studio import (
    API,
    BRAND,
    HEADER,
    image_bytes,
    request_for,
    submit,
    uploaded,
    wait_for,
)

pytest_plugins = ["test_studio"]


def sheet(api, content, bindings="{}", suffix=".csv"):
    return api.post(
        API + "/imports",
        files={"file": ("sheet" + suffix, content, "application/octet-stream")},
        data={"bindings": bindings},
    )


def test_csv_import(api):
    import json

    a = uploaded(api)
    raw = "sku,name,assets,targets,dimensions,facts\n001,杯子,cup.jpg,US/en-US|JP/ja-JP,18cm,红色"
    report = sheet(
        api, raw.encode("utf-8-sig"), json.dumps({"cup.jpg": a["id"]})
    ).json()
    assert report["errors"] == []
    item = report["items"][0]
    assert item["product_version"] == "001" and item["ordered_assets"] == [a["id"]]
    assert len(item["targets"]) == 2
    report = sheet(api, (raw + "\n001,test,missing.jpg,ZH/zh,,").encode()).json()
    assert report["errors"] and report["rows"] == 2
    assert sheet(api, b"foo,bar\n1,2\n").status_code == 422
    assert sheet(api, b"junk", suffix=".xlsx").status_code == 422


def test_xlsx_import(api):
    from openpyxl import Workbook

    doc = Workbook()
    doc.active.append(["SKU", "商品名称", "图片", "目标市场", "商品尺寸", "卖点"])
    doc.active.append(["001", "杯子", uploaded(api)["id"], "", "", "大容量"])
    data = io.BytesIO()
    doc.save(data)
    report = sheet(api, data.getvalue(), suffix=".xlsx").json()
    assert report["items"][0]["product_version"] == "001"
    assert report["items"][0]["targets"] == [{"market": "US", "locale": "en-US"}]


def production(api):
    a = uploaded(api)
    return {
        "items": [
            {
                "product_version": "001",
                "name": "商品测试",
                "ordered_assets": [a["id"]],
                "targets": [{"market": "US", "locale": "en-US"}],
                "facts": "A red cup",
            }
        ],
        "image_counts": {"scene": 1},
        "brand_version": "v1",
        "template_version": "v1",
        "purpose": "organic_export",
        "profiles": ["tt_photo", "ig_carousel", "fb_feed"],
        "production": {"model": "local", "brand": BRAND},
    }


def prepare(api, data):
    res = api.post(API + "/plans", json=data)
    res.raise_for_status()
    plan = res.json()
    return {
        "plan_id": plan["plan_id"],
        "hash": plan["hash"],
        "confirmed_calls": plan["cloud_calls"],
        "confirm": True,
    }


def run(api, body, key=HEADER):
    resp = api.post(API + "/batches", headers=key, json=body)
    resp.raise_for_status()
    return resp.json()


def wait(api, bid):
    until = time.monotonic() + 100
    while time.monotonic() < until:
        batch = api.get(API + "/batches/" + bid).json()
        if batch["status"] not in ("queued", "running"):
            return batch
        time.sleep(0.15)
    pytest.fail("batch stalled")


def test_batch_delivery(api, app):
    from app.auth import account

    body = prepare(api, production(api))
    assert (
        api.post(
            API + "/batches", headers=HEADER, json={**body, "confirm": False}
        ).status_code
        == 422
    )
    job = run(api, body)
    assert run(api, body)["id"] == job["id"]
    assert run(api, body, {"Idempotency-Key": "another"})["id"] == job["id"]
    batch = wait(api, job["id"])
    assert batch["status"] == "succeeded", batch
    assert batch["completed"] == batch["total"] == 3
    base = API + "/batches/" + job["id"]
    outputs = api.get(base + "/files").json()["items"]
    assert len(outputs) == 3
    sizes = set()
    for f in outputs:
        with Image.open(io.BytesIO(api.get(f["url"]).content)) as image:
            sizes.add(image.size)
            assert image.format == "JPEG"
    assert sizes == {(1080, 1920), (1080, 1350), (1080, 1080)}
    with ZipFile(io.BytesIO(api.get(base + "/archive").content)) as z:
        assert (
            z.testzip() is None
            and len(z.namelist()) == 4
            and "manifest.json" in z.namelist()
        )
    app.dependency_overrides[account] = lambda: "another"
    for url in (base, base + "/files", base + "/archive", outputs[0]["url"]):
        assert api.get(url).status_code == 404
    assert api.get(API + "/batches").json()["total"] == 0
    assert api.post(API + "/batches", headers=HEADER, json=body).status_code == 404


def test_guardrails(api):
    data = production(api)
    data["items"][0]["name"] = "保温杯 @图2"
    check = api.post(API + "/plans", json=data).json()
    assert not check["executable"] and check["blocked"][0]["kind"] == "reference"
    data["items"][0]["name"] = "保温杯"
    data["image_counts"] = {"size": 1}
    body = prepare(api, data)
    assert api.post(API + "/batches", headers=HEADER, json=body).status_code == 409
    data["production"]["model"] = "cloud"
    data["image_counts"] = {"scene": 1}
    data["production"]["provider_id"] = "a" * 32
    assert api.post(API + "/plans", json=data).status_code == 404
    s = request_for(data["items"][0]["ordered_assets"][0])
    s.update(model="cloud", provider_id="a" * 32)
    assert api.post(API + "/creations", headers=HEADER, json=s).status_code == 404


def test_video_delivery(api):
    import subprocess

    import imageio_ffmpeg

    data = production(api)
    data.update(
        image_counts={},
        profiles=["ig_reels"],
        video={"variants": 1, "duration_sec": 15, "generated_clip_sec": 0},
    )
    job = run(api, prepare(api, data))
    result = wait(api, job["id"])
    assert result["status"] == "succeeded", result
    f = api.get(API + "/batches/" + job["id"] + "/files").json()["items"][0]
    assert api.get(f["url"], headers={"Range": "bytes=0-99"}).status_code == 206
    mp4 = api.get(f["url"]).content
    probe = subprocess.run(
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-hide_banner",
            "-i",
            "pipe:0",
            "-f",
            "null",
            "-",
        ],
        input=mp4,
        capture_output=True,
        timeout=45,
        check=True,
    )
    meta = probe.stderr.decode(errors="replace")
    for marker in ["h264", "1080x1920", "30 fps", "aac", "48000 Hz", "00:00:15"]:
        assert marker in meta, meta
    decoded = subprocess.run(
        [
            imageio_ffmpeg.get_ffmpeg_exe(),
            "-loglevel",
            "error",
            "-i",
            "pipe:0",
            "-vf",
            "fps=1,scale=108:192",
            "-frames:v",
            "4",
            "-pix_fmt",
            "gray",
            "-f",
            "rawvideo",
            "pipe:1",
        ],
        input=mp4,
        capture_output=True,
        check=True,
        timeout=30,
    ).stdout
    # Inside the first shot the product moves while the caption stays in place.
    a, b = decoded[: 108 * 192], decoded[-108 * 192 :]
    assert (
        len(a) == len(b) == 108 * 192
        and sum(abs(x - y) for x, y in zip(a, b, strict=True)) > 2000
    )


def cloud_setup(api, app, data, calls, code=200):
    def fake(req):
        calls.append(req)
        assert req.headers["Authorization"] == "Bearer " + SECRET
        assert req.url.path == "/v1/images/edits" and req.method == "POST"
        assert OPENAI["model"].encode() in req.content
        img = base64.b64encode(image_bytes()).decode()
        return httpx.Response(code, json={"data": [{"b64_json": img}]})

    app.state.store.provider_transport = httpx.MockTransport(fake)
    provider = create(api)
    data["production"].update(model="cloud", provider_id=provider["id"])
    return provider["id"]


def test_provider_end_to_end(api, app):
    data, calls = production(api), []
    pid = cloud_setup(api, app, data, calls)
    single = request_for(data["items"][0]["ordered_assets"][0])
    single.update(provider_id=pid, model="cloud")
    done = wait_for(api, submit(api, single))
    assert done["status"] == "succeeded", done
    assert len(calls) == 1 and SECRET not in str(done)
    plan = prepare(api, data)
    assert plan["confirmed_calls"] == 3
    check = api.get(API + "/plans/" + plan["plan_id"])
    assert SECRET not in check.text and pid in check.text
    mismatch = {**plan, "confirmed_calls": 2}
    assert api.post(API + "/batches", headers=HEADER, json=mismatch).status_code == 422
    assert len(calls) == 1
    batch = run(api, plan)
    assert wait(api, batch["id"])["completed"] == 3
    assert run(api, plan)["id"] == batch["id"]
    assert len({c.headers["Idempotency-Key"] for c in calls}) == len(calls) == 4


def test_cloud_pauses_after_first_failure(api, app):
    data, calls = production(api), []
    cloud_setup(api, app, data, calls, code=429)
    data["items"][0]["targets"].append({"market": "JP", "locale": "ja-JP"})
    run_id = run(api, prepare(api, data))["id"]
    base = API + "/batches/" + run_id
    assert wait(api, run_id)["status"] == "paused"
    assert len(calls) == 1
    assert api.get(base + "/items?failed=true").json()["total"] == 1
    assert api.post(base + "/cancel").json()["status"] == "cancelled"
    assert api.post(base + "/resume").status_code == 409
    assert [x["status"] for x in api.get(base + "/items").json()["items"]] == [
        "failed",
        "cancelled",
    ]
    assert len(calls) == 1


def test_cloud_cover_survives_encoder_error(api, app, monkeypatch):
    data, calls = production(api), []
    cloud_setup(api, app, data, calls)
    data.update(
        image_counts={},
        profiles=["tt_video", "ig_reels", "fb_reels"],
        video={"variants": 2, "duration_sec": 15, "generated_clip_sec": 0},
    )

    def fail(*args):
        raise FileNotFoundError

    monkeypatch.setattr("app.production.movie", fail)
    plan = prepare(api, data)
    assert plan["confirmed_calls"] == 1
    bid = run(api, plan)["id"]
    result = wait(api, bid)
    assert result["status"] == "failed" and result["completed"] == 0
    assert len(calls) == 1
    unit = api.get(API + "/batches/" + bid + "/items").json()["items"][0]
    cover = api.get(API + "/assets/" + unit["cover_asset_id"]).json()
    assert cover["width"] == 1080 and cover["height"] == 1920
    assert api.get(cover["url"]).status_code == 200


def test_cloud_lease_blocks_later_spending_until_manual_resume(api, app):
    from datetime import timedelta

    from app.batches import Unit
    from app.production import execute_unit
    from app.storage import utcnow
    from sqlalchemy import select

    q = app.state.production
    q.close()
    data, calls = production(api), []
    cloud_setup(api, app, data, calls)
    data["profiles"] = ["fb_feed"]
    data["items"][0]["targets"].append({"market": "JP", "locale": "ja-JP"})
    bid = run(api, prepare(api, data))["id"]
    with q.store.session.begin() as db:
        first, second = db.scalars(select(Unit).order_by(Unit.position)).all()
        first.status, first.fence = "running", "stale-worker"
        first.available_at = utcnow() + timedelta(minutes=2)
    assert q.next_id() is None
    execute_unit(q.store, q.cloud, second.id)
    assert not calls
    with q.store.session.begin() as db:
        db.get(Unit, first.id).available_at = utcnow() - timedelta(seconds=1)
    assert q.next_id() is None
    assert wait(api, bid)["status"] == "paused"
    assert api.post(API + "/batches/" + bid + "/resume").status_code == 200
    assert q.next_id() == second.id
    execute_unit(q.store, q.cloud, second.id)
    assert len(calls) == 1 and wait(api, bid)["status"] == "partial"
