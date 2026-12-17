"""The transport never leaves this test process."""

import base64
import json
import time
from datetime import timedelta

import httpx
import pytest
from app import providers
from app.auth import account
from app.film import Film
from app.storage import API, utcnow
from test_film import ROOT, clip, photo
from test_providers import GEMINI, SECRET, create

pytest_plugins = ["test_film"]
MODEL = "gemini-omni-1.2-flash"
HEADER = {"Idempotency-Key": "test-cloud"}


@pytest.fixture()
def service(films, monkeypatch):
    monkeypatch.delenv("MEDIA_PROVIDER_KEY", raising=False)
    films.app.include_router(providers.router, prefix=API)
    films.app.state.store.provider_transport = httpx.MockTransport(
        lambda req: pytest.fail("Unexpected external call")
    )
    p = create(films, {**GEMINI, "model": MODEL})
    data = {
        "version": 1,
        "tool": "video-creation",
        "provider_id": p["id"],
        "authorize_cloud": True,
        "ratio": "16:9",
        "duration": 3,
        "script": "slow push",
        "captions": False,
    }
    return films, data


def wait(client, res):
    assert res.status_code == 200, res.text
    for _ in range(200):
        job = client.get(ROOT + "/" + res.json()["id"]).json()
        if job["status"] in ("succeeded", "failed"):
            return job
        time.sleep(0.1)
    pytest.fail("No cloud terminal status")


@pytest.mark.parametrize("mode", ["create", "image", "extend", "edit"])
def test_one_request_including_image_video_text_then_replay(
    service, mode, tmp_path, caplog
):
    client, data = service
    source = clip(client, tmp_path, True)
    if mode in ("image", "edit"):
        data["images"] = [photo(client)]
    if mode in ("extend", "edit"):
        data.update(tool="video-editing", clips=[source["id"]], remote_mode=mode)
    result = client.get(source["url"]).content
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "model": MODEL,
                "steps": [
                    {
                        "type": "user_input",
                        "content": [{"type": "video", "data": "fake"}],
                    },
                    {
                        "type": "model_output",
                        "content": [
                            {
                                "type": "video",
                                "mime_type": "video/mp4",
                                "data": base64.b64encode(result).decode(),
                            }
                        ],
                    },
                ],
            },
        )

    client.app.state.store.provider_transport = httpx.MockTransport(handler)
    response = client.post(ROOT, json=data, headers=HEADER)
    job = wait(client, response)
    assert job["status"] == "succeeded", job
    assert job["seconds"] == 3 and job["width"] == 640
    assert SECRET not in json.dumps(job) and SECRET not in caplog.text
    assert client.get(job["url"]).content == result
    assert client.post(ROOT, json=data, headers=HEADER).json()["id"] == job["id"]
    assert len(seen) == 1
    req = seen[0]
    assert req.method == "POST" and str(req.url) == GEMINI["base_url"] + "/interactions"
    assert req.headers["x-goog-api-key"] == SECRET
    body = json.loads(req.content)
    assert body["store"] is False and body["background"] is False
    assert body["model"] == MODEL
    assert (
        body["input"][-1]["type"] == "text" and "slow push" in body["input"][-1]["text"]
    )
    if mode in ("image", "edit"):
        assert base64.b64decode(body["input"][-2]["data"]).startswith(b"\xff\xd8")
    if mode in ("edit", "extend"):
        assert body["input"][0]["mime_type"] == "video/mp4"
        assert b"ftyp" in base64.b64decode(body["input"][0]["data"])[:16]
    if mode == "create":
        assert body["response_format"] == {
            "type": "video",
            "duration": "3s",
            "resolution": "720p",
            "aspect_ratio": "16:9",
        }


def test_cloud_forbidden_configs(service, monkeypatch):
    client, data = service
    monkeypatch.setenv("MEDIA_PROVIDER_ALLOWED_HOSTS", "gateway.test")
    gateway = create(
        client,
        {
            **GEMINI,
            "base_url": "https://gateway.test/v1beta",
            "name": "gateway",
            "model": MODEL,
        },
    )
    retired = create(
        client, {**GEMINI, "name": "old", "model": "veo-3.1-generate-preview"}
    )
    for delta in [
        {"authorize_cloud": False},
        {"provider_id": gateway["id"]},
        {"provider_id": retired["id"]},
        {"duration": 16},
        {"ratio": "1:1"},
        {"script": ""},
    ]:
        assert (
            client.post(ROOT, json={**data, **delta}, headers=HEADER).status_code == 422
        )
    client.app.dependency_overrides[account] = lambda: "other"
    assert client.post(ROOT, json=data, headers=HEADER).status_code == 404


@pytest.mark.parametrize("bad", ["redirect", "uri", "bad_video", "timeout", "error"])
def test_refuses_external_download_and_never_retries(service, bad, caplog):
    client, data = service
    calls = []

    def handler(request):
        calls.append(request)
        if bad == "timeout":
            raise httpx.ReadTimeout(SECRET)
        if bad == "redirect":
            return httpx.Response(
                302, headers={"Location": "https://other.test/" + SECRET}
            )
        if bad == "error":
            return httpx.Response(401, json={"error": SECRET})
        part = (
            {
                "type": "video",
                "mime_type": "video/mp4",
                "uri": "https://other.test/" + SECRET,
            }
            if bad == "uri"
            else {"type": "video", "mime_type": "video/mp4", "data": "aW52YWxpZA=="}
        )
        return httpx.Response(
            200,
            json={
                "status": "completed",
                "model": MODEL,
                "steps": [{"type": "model_output", "content": [part]}],
            },
        )

    client.app.state.store.provider_transport = httpx.MockTransport(handler)
    item = wait(client, client.post(ROOT, json=data, headers=HEADER))
    assert item["status"] == "failed" and not item["url"]
    assert SECRET not in json.dumps(item) and SECRET not in caplog.text
    assert len(calls) == 1


def test_abandoned_paid_request_stays_failed(service):
    client, data = service
    store = client.app.state.store
    with store.session.begin() as db:
        job = Film(
            owner="local",
            key="abandoned",
            tool="video-creation",
            status="running",
            lease=utcnow() - timedelta(seconds=1),
            config=data,
            sources=[],
            width=1280,
            height=720,
            seconds=3,
        )
        db.add(job)
    client.app.state.film.wake.set()
    for _ in range(50):
        item = client.get(ROOT + "/" + job.id).json()
        if item["status"] == "failed":
            break
        time.sleep(0.05)
    assert item["status"] == "failed" and "核对" in item["error"]
