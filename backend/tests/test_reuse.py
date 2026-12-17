import io
import json

import httpx
import pytest
from app.auth import account
from PIL import Image
from test_providers import GEMINI, OPENAI, create
from test_studio import API, request_for, submit, uploaded, wait_for
from test_visual import finish
from test_visual import submit as render

pytest_plugins = ["test_studio"]
SAVE = API + "/visual/save-assets"


@pytest.mark.parametrize("preset", [OPENAI, GEMINI])
def test_saved_multimodal_writer(api, preset):
    provider = create(api, {**preset, "model": "vision-text"})
    requests = []

    def reply(req):
        requests.append(req)
        data = json.loads(req.content)
        if preset is GEMINI:
            assert req.url.path.endswith("/models/vision-text:generateContent")
            assert (
                data["contents"][0]["parts"][1]["inlineData"]["mimeType"]
                == "image/jpeg"
            )
            return httpx.Response(
                200,
                json={"candidates": [{"content": {"parts": [{"text": "商品描述"}]}}]},
            )
        assert data["model"] == "vision-text"
        assert data["messages"][0]["content"][1]["image_url"]["url"].startswith(
            "data:image/jpeg;base64,"
        )
        return httpx.Response(
            200, json={"choices": [{"message": {"content": "商品描述"}}]}
        )

    api.app.state.store.provider_transport = httpx.MockTransport(reply)
    aid = uploaded(api)["id"]
    payload = {
        "description": "保温杯",
        "asset_ids": [aid],
        "provider_id": provider["id"],
    }
    assert api.post(API + "/assist", json=payload).status_code == 422
    assert not requests
    payload["use_cloud"] = True
    assert api.post(API + "/assist", json=payload).json() == {"text": "商品描述"}
    api.app.dependency_overrides[account] = lambda: "other"
    payload["asset_ids"] = [uploaded(api)["id"]]
    assert api.post(API + "/assist", json=payload).status_code == 404
    assert len(requests) == 1


def test_save_assets_in_order_once_restore_and_forbid_cross_account(api):
    j = finish(api, render(api, prompt="Spring", count=2))
    ids = [x["id"] for x in reversed(j["outputs"])]
    data = {"source": "visual", "job_id": j["id"], "ids": ids}
    assert api.post(SAVE, json={**data, "ids": [ids[0]] * 2}).status_code == 422
    assert api.post(SAVE, json={**data, "ids": [ids[0], "a" * 32]}).status_code == 404
    assert api.get(API + "/assets").json()["total"] == 0
    saved = api.post(SAVE, json=data).raise_for_status().json()
    assert api.post(SAVE, json=data).json() == saved
    assert len(saved) == 2
    for a, b in zip(saved, reversed(j["outputs"]), strict=True):
        assert a["name"] == b["name"]
        assert api.get(a["url"]).content == api.get(b["url"]).content
    api.delete(API + "/assets/" + saved[0]["id"]).raise_for_status()
    assert api.get(API + "/assets").json()["total"] == 1
    assert api.post(SAVE, json=data).json() == saved
    assert api.get(API + "/assets").json()["total"] == 2
    api.app.dependency_overrides[account] = lambda: "other"
    assert api.post(SAVE, json=data).status_code == 404
    assert api.get(saved[1]["url"]).status_code == 404


def test_save_studio_results_for_films(api):
    j = wait_for(api, submit(api, request_for(uploaded(api)["id"])))
    data = {"source": "studio", "job_id": j["id"], "ids": [j["outputs"][0]["id"]]}
    res = api.post(SAVE, json=data).raise_for_status().json()
    with Image.open(io.BytesIO(api.get(res[0]["url"]).content)) as im:
        assert im.size == (1024, 1024)
    r = api.post(
        API + "/films",
        json={
            "version": 1,
            "tool": "video-creation",
            "duration": 3,
            "images": [res[0]["id"]],
        },
        headers={"Idempotency-Key": "saved-product"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["config"]["images"] == [res[0]["id"]]


def test_oversized_png_is_resized_without_modifying_source(api):
    j = finish(api, render(api, prompt="Essentials", count=1))
    item = j["outputs"][0]
    with api.app.state.store.existing(item["id"]).open("ab") as file:
        file.write(bytes(10 * 1024**2))
    original = api.get(item["url"]).content
    data = {"source": "visual", "job_id": j["id"], "ids": [item["id"]]}
    result = api.post(SAVE, json=data).raise_for_status().json()
    response = api.get(result[0]["url"])
    assert response.headers["content-type"] == "image/jpeg"
    assert api.get(item["url"]).content == original
