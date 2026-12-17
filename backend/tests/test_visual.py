"""Exercise the production queue, file storage and HTTP boundaries without network access."""

import base64
import io
import json
import time
from concurrent.futures import ThreadPoolExecutor
from zipfile import ZipFile

import httpx
import pytest
from app.auth import account
from PIL import Image, ImageDraw
from test_providers import GEMINI, OPENAI, SECRET, create
from test_studio import API, BRAND, HEADER, image_bytes, uploaded

pytest_plugins = ["test_studio"]
PATH = API + "/visual"


def submit(api, tool="goods-image", key="test-creation", **config):
    result = api.post(
        PATH,
        json=dict(brand=BRAND, tool=tool, **config),
        headers={"Idempotency-Key": key},
    )
    assert result.status_code < 300, result.text
    return result.json()


def finish(api, job, expected="succeeded"):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        result = api.get(PATH + "/" + job["id"]).json()
        if result["status"] in ("succeeded", "failed"):
            assert result["status"] == expected, result
            assert len(result["outputs"]) == result["completed"]
            return result
        time.sleep(0.03)
    pytest.fail(f"图片处理超时 {job['id']}")


def output(api, job, index=0):
    response = api.get(job["outputs"][index]["url"])
    assert response.headers["content-type"] == "image/png"
    return Image.open(io.BytesIO(response.content))


def test_invalid_visual_mentions_rejected_before_call():
    from app.visual_config import CONFIG

    body = {
        "tool": "clothing-image-set",
        "brand": BRAND,
        "assets": ["a" * 32],
        "options": {"counts": {"model": 1}},
    }
    assert (
        CONFIG.validate_python({**body, "description": "@图１"}).description == "@图1"
    )
    for text in ("@图2", "@图11", "@已移除", "@图٠"):
        with pytest.raises(ValueError):
            CONFIG.validate_python({**body, "prompt": text})


def test_text_poster_idempotency_archive_and_owner(api):
    def start(_):
        return submit(api, prompt="轻盈夏日", count=2, ratio="3:4")

    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = list(pool.map(start, range(8)))
    assert len({job["id"] for job in jobs}) == 1
    result = finish(api, jobs[0])
    assert result["total"] == result["completed"] == 2
    assert result["config"]["prompt"] == "轻盈夏日"
    assert output(api, result).size == (768, 1024)
    assert output(api, result).tobytes() != output(api, result, 1).tobytes()
    url = PATH + "/" + result["id"]
    with ZipFile(io.BytesIO(api.get(url + "/archive").content)) as archive:
        assert archive.namelist() == [x["name"] for x in result["outputs"]]
        assert archive.testzip() is None
    assert api.get(PATH + "?offset=1&limit=2").json() == {"items": [], "total": 1}
    assert (
        api.post(
            PATH,
            headers=HEADER,
            json={"tool": "goods-image", "brand": BRAND, "prompt": "另一次"},
        ).status_code
        == 409
    )
    asset = uploaded(api)
    api.app.dependency_overrides[account] = lambda: "other"
    assert api.get(PATH).json()["total"] == 0
    for link in (url, url + "/archive", result["outputs"][0]["url"]):
        assert api.get(link).status_code == 404
    assert (
        api.post(
            PATH,
            headers=HEADER,
            json={"tool": "goods-image", "brand": BRAND, "assets": [asset["id"]]},
        ).status_code
        == 404
    )


def test_visual_history_filter_multi_download_and_local_labels(api):
    product = uploaded(api)["id"]
    first = finish(
        api,
        submit(
            api,
            "clothing-image-set",
            assets=[product],
            options={"counts": {"model": 1}},
            description="夹克 50% off",
        ),
    )
    assert "服装展示" in first["outputs"][0]["name"]
    second = finish(api, submit(api, key="history-other", prompt="春天"))
    for query in [{"q": "50%"}, {"q": "夹克"}, {"tool": "clothing-image-set"}]:
        page = api.get(PATH, params=query).json()
        assert page["total"] == 1 and page["items"][0]["id"] == first["id"]
    assert (
        api.get(PATH, params={"start": "2020-02-02", "end": "2020-01-01"}).status_code
        == 422
    )
    assert api.get(PATH, params={"end": "2020-01-01"}).json()["total"] == 0
    path = PATH + "/export/archive"
    params = {"ids": [first["id"], second["id"]]}
    result = api.get(path, params=params)
    assert result.status_code == 200
    with ZipFile(io.BytesIO(result.content)) as archive:
        assert [x.split("/")[0] for x in archive.namelist()] == params["ids"]
        assert archive.testzip() is None
    assert api.get(path, params={"ids": [first["id"]] * 2}).status_code == 422
    api.app.dependency_overrides[account] = lambda: "other"
    assert api.get(path, params=params).status_code == 404


def test_clothing_outputs_and_reference_ratios(api):
    product = uploaded(api)["id"]
    model = uploaded(api, "green")["id"]
    ref = uploaded(api, "blue")["id"]
    result = finish(
        api,
        submit(
            api,
            "clothing-image-set",
            assets=[product],
            references=[model],
            options={
                "counts": {
                    "model": 1,
                    "scene": 1,
                    "social": 1,
                    "feature": 1,
                    "size": 1,
                },
                "dimensions": "S 90 cm / M 100 cm",
                "aplus": "long",
            },
            description="夏日衬衫",
        ),
    )
    assert result["completed"] == 6
    assert output(api, result, 5).size == (970, 1800)
    assert len({output(api, result, i).tobytes() for i in range(6)}) == 6
    result = finish(
        api,
        submit(
            api,
            "product-scene-swap",
            key="swap",
            assets=[product],
            references=[model, ref],
            options={"strength": "strong"},
            count=2,
        ),
    )
    assert result["completed"] == 4
    assert output(api, result).size == (1024, 868)
    assert output(api, result).tobytes() != output(api, result, 2).tobytes()
    result = finish(
        api,
        submit(
            api,
            "marketing-poster",
            key="poster",
            assets=[product],
            options={
                "promotion": "夏日活动",
                "price": "89.99",
                "currency": "CNY",
                "deadline": "2027-08-31",
            },
        ),
    )
    assert result["completed"] == 1


def test_eraser_fills_mask_only_and_retoucher_preserves_original(api):
    raw = io.BytesIO()
    source = Image.new("RGB", (200, 100), (70, 130, 175))
    ImageDraw.Draw(source).rectangle((85, 46, 115, 54), fill="black")
    source.save(raw, "PNG")
    asset = api.post(
        API + "/assets", files={"file": ("dot.png", raw.getvalue(), "image/png")}
    ).json()
    result = finish(
        api,
        submit(
            api,
            "ai-eraser",
            assets=[asset["id"]],
            options={"strokes": [{"points": [[0.4, 0.5], [0.6, 0.5]], "radius": 0.08}]},
        ),
    )
    restored = output(api, result)
    assert restored.size == (200, 100)
    assert restored.getpixel((100, 50))[2] > 165
    assert restored.getpixel((10, 10))[:3] == (70, 130, 175)
    result = finish(
        api,
        submit(
            api,
            "product-retouching",
            key="retouch",
            assets=[asset["id"]],
            options={"brightness": 50, "sharpness": 0, "contrast": 0, "saturation": 0},
        ),
    )
    assert output(api, result).size == (200, 100)
    assert output(api, result).getpixel((10, 10))[1] > 180
    assert api.get(asset["url"]).content == raw.getvalue()


def test_white_key_is_opt_in_for_open_handles_and_preserves_alpha():
    from app.visual_config import CutoutOptions
    from app.visual_pixels import cutout

    source = Image.new("RGBA", (160, 160), "white")
    ImageDraw.Draw(source).ellipse((10, 10, 150, 150), outline="orange", width=19)
    default = cutout(source.copy(), CutoutOptions())
    assert default.getpixel((80, 80))[-1] == 255
    opened = cutout(source.copy(), CutoutOptions(white_key=True))
    assert opened.getpixel((80, 80))[-1] == 0
    assert opened.getpixel((80, 15)) == (255, 165, 0, 255)
    default.putpixel((0, 0), (0, 0, 0, 0))
    assert cutout(default, CutoutOptions(white_key=True)).getpixel((80, 80))[-1] == 255


def test_local_poster_renders_entered_title(monkeypatch, tmp_path):
    from app import visual_render
    from app.visual_config import Poster, Target

    photo = tmp_path / "p.png"
    photo.write_bytes(image_bytes())
    body = Poster(
        tool="marketing-poster",
        brand=BRAND,
        assets=["d" * 32],
        description="Everyday cardigan",
        prompt="SOFT KNIT",
        options={"promotion": "NEW SEASON"},
    )
    lines = []
    monkeypatch.setattr(
        visual_render, "letter", lambda canvas, text, *args: lines.append(text)
    )
    visual_render.poster(body, Target("poster", "营销海报"), [photo], (819, 1024))
    assert lines[0] == "SOFT KNIT"
    assert "NEW SEASON" in " ".join(lines)


def test_cutout_preserves_alpha_and_padding(api):
    images = [uploaded(api, c)["id"] for c in ("red", "green")]
    result = finish(api, submit(api, "batch-image-cutout", assets=images))
    assert result["total"] == result["completed"] == 2
    assert output(api, result).size == (223, 189)
    assert output(api, result).getpixel((0, 0))[3] == 0
    assert output(api, result).getpixel((100, 100)) == (255, 0, 0, 255)
    colored = finish(
        api,
        submit(
            api,
            "batch-image-cutout",
            key="padded",
            assets=images[:1],
            options={"size": "1601", "background": "#332211"},
        ),
    )
    assert output(api, colored).size == (1601, 1601)
    assert output(api, colored).getpixel((0, 0))[:3] == (51, 34, 17)


def test_local_swap_uses_all_product_angles_in_one_variant(api):
    ids = [uploaded(api, c)["id"] for c in ("red", "blue", "white")]
    result = finish(
        api, submit(api, "product-scene-swap", assets=ids[:2], references=ids[2:])
    )
    pixels = output(api, result).getcolors(1024 * 1024)
    assert {(255, 0, 0), (0, 0, 255)} <= {color for _, color in pixels}


def test_no_cleanup_of_existing_file_if_output_creation_collides(api, monkeypatch):
    from app import visual

    asset = uploaded(api)
    real_id = visual.new_id
    ids = iter([real_id(), asset["id"]])
    monkeypatch.setattr(visual, "new_id", lambda: next(ids))
    finish(api, submit(api, prompt="春日"), "failed")
    assert api.get(asset["url"]).content == image_bytes()


@pytest.mark.parametrize(
    "tool,options,extra",
    [
        ("goods-image", {}, {"assets": []}),
        ("clothing-image-set", {"counts": {"size": 1}}, {}),
        ("clothing-image-set", {"counts": {"feature": 5}}, {}),
        ("product-scene-swap", {"strength": "exact"}, {}),
        ("marketing-poster", {"price": "49"}, {}),
        ("product-retouching", {"brightness": 120}, {}),
        ("ai-eraser", {"strokes": []}, {}),
        ("ai-eraser", {"strokes": [{"points": [[1.1, 0.5]], "radius": 0.04}]}, {}),
        ("image-translation", {"targets": ["英语"]}, {}),
        ("image-translation", {"targets": ["英语", "英语"]}, {"model": "cloud"}),
        ("batch-image-cutout", {"background": "red"}, {}),
        ("batch-image-cutout", {}, {"model": "cloud"}),
    ],
)
def test_invalid_configuration_does_not_create_jobs(api, tool, options, extra):
    data = {
        "tool": tool,
        "brand": BRAND,
        "assets": [uploaded(api)["id"]],
        "options": options,
    }
    assert api.post(PATH, json=data | extra, headers=HEADER).status_code == 422
    assert api.get(PATH).json()["total"] == 0


def test_openai_generations_batch_translation_partial_failure_and_replay(api):
    calls = []

    def respond(request):
        calls.append(request)
        if len(calls) == 3:
            return httpx.Response(503, text=SECRET)
        return httpx.Response(
            200, json={"data": [{"b64_json": base64.b64encode(image_bytes()).decode()}]}
        )

    api.app.state.store.provider_transport = httpx.MockTransport(respond)
    pid = create(api, OPENAI)["id"]
    finish(api, submit(api, prompt="蓝色水杯", model="cloud", provider_id=pid))
    assert calls[0].url.path == "/v1/images/generations"
    assert "蓝色水杯" in json.loads(calls[0].content)["prompt"]
    args = {
        "assets": [uploaded(api)["id"], uploaded(api, "green")["id"]],
        "model": "cloud",
        "provider_id": pid,
        "options": {"source": "日语", "targets": ["德语", "英语"]},
    }
    result = finish(
        api, submit(api, "batch-image-translation", key="t", **args), "failed"
    )
    assert result["total"] == 4 and result["completed"] == 1
    assert output(api, result).width == 1024
    assert SECRET not in json.dumps(result)
    assert submit(api, "batch-image-translation", key="t", **args)["id"] == result["id"]
    assert len(calls) == 3
    assert len({c.headers["Idempotency-Key"] for c in calls}) == 3
    for request, target in zip(calls[1:], ["德语", "英语"]):
        assert request.url.path == "/v1/images/edits"
        assert request.content.count(b'name="image[]"') == 1
        assert "日语".encode() in request.content and target.encode() in request.content
        assert "商品.png".encode() not in request.content


def test_gemini_uses_only_selected_reference_and_returns_images(api):
    calls = []

    def respond(request):
        calls.append(json.loads(request.content)["contents"][0]["parts"])
        data = base64.b64encode(image_bytes(color="green")).decode()
        parts = [
            {"text": "ok"},
            {"inlineData": {"data": data, "mimeType": "image/png"}},
        ]
        return httpx.Response(200, json={"candidates": [{"content": {"parts": parts}}]})

    api.app.state.store.provider_transport = httpx.MockTransport(respond)
    pid = create(api, GEMINI)["id"]
    body = {"model": "cloud", "provider_id": pid, "ratio": "1:1"}
    finish(api, submit(api, prompt="新品", **body))
    urls = [uploaded(api, c)["id"] for c in ["red", "white", "green", "blue"]]
    result = finish(
        api,
        submit(
            api,
            "product-scene-swap",
            key="references",
            assets=urls[:2],
            references=urls[2:],
            options={"strength": "exact"},
            **body,
        ),
    )
    assert result["total"] == 2 and output(api, result).size == (1024, 1024)
    assert [len(parts) for parts in calls] == [1, 4, 4]
    assert calls[1][1:3] == calls[2][1:3]
    assert calls[1][-1] != calls[2][-1]
    assert "完全参考" in calls[1][0]["text"]


def test_restart_resumes_local_but_never_reissues_unknown_cloud_work(api):
    from app.visual import VisualJob, VisualQueue

    state = api.app.state
    state.visual.close()
    with state.store.session.begin() as db:
        local, cloud = [
            VisualJob(
                owner="local",
                key=model,
                status="running",
                total=1,
                fence="expired",
                config={
                    "tool": "goods-image",
                    "brand": BRAND,
                    "prompt": "新品",
                    "model": model,
                },
            )
            for model in ["local", "cloud"]
        ]
        db.add_all([local, cloud])
    calls = []
    state.cloud.images = True
    state.cloud.transport = httpx.MockTransport(lambda req: calls.append(req))
    workers = [VisualQueue(state.store, state.cloud) for _ in range(2)]
    try:
        assert finish(api, {"id": local.id})["completed"] == 1
        assert finish(api, {"id": cloud.id}, "failed")["completed"] == 0
        assert calls == []
    finally:
        for queue in workers:
            queue.close()
