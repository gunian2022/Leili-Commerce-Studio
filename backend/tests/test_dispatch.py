"""Phase 4. All network transports here are in-process fixtures."""

import base64
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from types import SimpleNamespace

import httpx
import pytest
from app.auth import account
from app.cloud import ProviderError
from app.storage import new_id, utcnow
from test_production import prepare, production
from test_providers import GEMINI, SECRET, create
from test_studio import (
    API,
    HEADER,
    image_bytes,
    request_for,
    submit,
    uploaded,
    wait_for,
)

pytest_plugins = ["test_studio"]
URL = API + "/dispatch"


def policy(api, **changes):
    previous = api.get(URL)
    previous.raise_for_status()
    return {**previous.json()["policy"], **changes}


def save(api, **changes):
    res = api.put(URL, json=policy(api, **changes))
    res.raise_for_status()
    return res.json()


def route(provider, *fallbacks, price=10, kind="image"):
    return {
        "provider_id": provider,
        "fallback_ids": list(fallbacks),
        "price_minor": price,
        "kind": kind,
    }


def test_routes_revision_capability_and_isolation(api, app):
    pid = create(api)["id"]
    vid = create(api, {**GEMINI, "model": "gemini-omni-1.2-flash"})["id"]
    old = policy(api)
    assert old["cloud_limit"] == 1
    for routes in [
        [route(pid, pid)],
        [route(pid, vid)],
        [route(vid)],
        [route(pid), route(pid)],
    ]:
        assert api.put(URL, json={**old, "routes": routes}).status_code == 422
    data = save(api, routes=[route(pid), route(vid, kind="video")], workers=5)
    assert data["policy"]["revision"] == 1
    assert api.put(URL, json=old).status_code == 409
    app.dependency_overrides[account] = lambda: "other"
    assert policy(api) == old
    assert api.put(URL, json={**old, "routes": [route(pid)]}).status_code == 404


def test_actual_image_clients_failover_and_ledger(api, app):
    first = create(api)["id"]
    second = create(api, GEMINI)["id"]
    save(
        api,
        routes=[route(first, second), route(second, price=16)],
        retries=2,
        daily_minor=16,
    )
    calls = []

    def handler(req):
        calls.append(req.url.host)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "60"})
        inline = {"data": base64.b64encode(image_bytes()).decode()}
        return httpx.Response(
            200, json={"candidates": [{"content": {"parts": [{"inlineData": inline}]}}]}
        )

    app.state.store.provider_transport = httpx.MockTransport(handler)
    cfg = {**request_for(uploaded(api)["id"]), "model": "cloud", "provider_id": first}
    assert wait_for(api, submit(api, cfg))["status"] == "succeeded"
    assert calls == ["api.openai.com", "generativelanguage.googleapis.com"]
    second_job = wait_for(api, submit(api, cfg, "another-key"))
    assert second_job["status"] == "failed" and "预算" in second_job["error"]
    assert len(calls) == 2
    report = api.get(URL)
    assert SECRET not in report.text
    metrics = report.json()["metrics"]
    assert (metrics["calls"], metrics["charged_minor"], metrics["held_minor"]) == (
        2,
        16,
        0,
    )
    assert (metrics["switched"], metrics["retried"], metrics["blocked"]) == (1, 1, 1)
    assert api.put(URL, json=policy(api, currency="USD")).status_code == 409


@pytest.mark.parametrize("failure", ["read", "bad", "500", "auth"])
def test_never_retry_ambiguous_or_credentials(api, app, failure):
    pid = create(api)["id"]
    save(api, routes=[route(pid)], retries=3)
    calls = []

    def handler(req):
        calls.append(req.url.host)
        if failure == "read":
            raise httpx.ReadTimeout(SECRET)
        return httpx.Response(
            {"500": 500, "bad": 200, "auth": 401}[failure], json={"oops": SECRET}
        )

    app.state.store.provider_transport = httpx.MockTransport(handler)
    cfg = {**request_for(uploaded(api)["id"]), "model": "cloud", "provider_id": pid}
    job = wait_for(api, submit(api, cfg))
    assert job["status"] == "failed" and len(calls) == 1
    report = api.get(URL)
    assert SECRET not in report.text and SECRET not in job["error"]
    assert report.json()["metrics"]["charged_minor"] == 10


def test_concurrent_daily_budget_and_active_ceiling(api, app):
    from app.dispatch import invoke

    pid = create(api)["id"]
    save(api, routes=[route(pid)], workers=8, cloud_limit=2, daily_minor=60)
    lock = Lock()
    peak = active = 0

    def one(_):
        job = SimpleNamespace(owner="local", created_at=utcnow())

        def send(client):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.12)
            with lock:
                active -= 1
            return True

        try:
            return invoke(app.state.store, job, "image", pid, new_id(), object(), send)
        except ProviderError as e:
            assert "预算" in str(e)
            return False

    with ThreadPoolExecutor(10) as pool:
        assert sum(pool.map(one, range(20))) == 6
    assert peak == 2
    m = api.get(URL).json()["metrics"]
    assert (m["active_cloud"], m["charged_minor"], m["blocked"]) == (0, 60, 14)


def test_video_plan_authorization_estimate_and_stale_quote(api):
    api.app.state.store.provider_transport = httpx.MockTransport(
        lambda req: pytest.fail("unexpected call")
    )
    vid = create(api, {**GEMINI, "model": "gemini-omni-1.2-flash"})["id"]
    data = production(api)
    data.update(
        profiles=["tt_video", "fb_reels"],
        image_counts={},
        video={
            "provider_id": vid,
            "variants": 2,
            "duration_sec": 15,
            "generated_clip_sec": 15,
        },
    )
    assert api.post(API + "/plans", json=data).status_code == 422
    data["video"]["authorize_cloud"] = True
    save(api, daily_minor=100)
    assert not api.post(API + "/plans", json=data).json()["executable"]
    save(api, routes=[route(vid, price=25, kind="video")], retries=1)
    result = api.post(API + "/plans", json=data).json()
    assert result["executable"] and result["cloud_calls"] == 4
    assert (
        result["quote"]["upper_minor"] == 100 and result["quote"]["max_attempts"] == 8
    )
    assert result["estimated_billing_units"]["generated_seconds"] == 60
    assert result["estimated_billing_units"]["generated_backgrounds"] == 0
    confirmation = prepare(api, data)
    save(api, daily_minor=80)
    assert (
        api.post(API + "/batches", headers=HEADER, json=confirmation).status_code == 409
    )
    assert not api.post(API + "/plans", json=data).json()["executable"]


def test_estimate_revision_and_destination_confirmed_at_submit(api):
    pid = create(api)["id"]
    spare = create(api, GEMINI)["id"]
    save(api, routes=[route(pid, spare), route(spare, price=23)], retries=1)
    result = api.get(
        URL + "/estimate", params={"kind": "image", "provider_id": pid, "count": 2}
    )
    assert result.status_code == 200
    q = result.json()
    assert q["upper_minor"] == 46 and q["destinations"][1]["url"] == GEMINI["base_url"]
    save(api, retries=0)
    body = {**request_for(uploaded(api)["id"]), "model": "cloud", "provider_id": pid}
    api.app.state.store.provider_transport = httpx.MockTransport(
        lambda req: pytest.fail("unexpected call")
    )
    res = api.post(
        API + "/creations",
        json=body,
        headers={**HEADER, "X-Dispatch-Revision": str(q["revision"])},
    )
    assert res.status_code == 409
    assert api.get(URL).json()["metrics"]["calls"] == 0


def test_safe_connect_retry_and_server_retry_after(api, app):
    pid = create(api)["id"]
    save(api, routes=[route(pid)], retries=3)
    seen = []

    def handler(req):
        seen.append(req.headers["Idempotency-Key"])
        if len(seen) == 1:
            raise httpx.ConnectTimeout("no route")
        return httpx.Response(429, headers={"Retry-After": "3600"})

    app.state.store.provider_transport = httpx.MockTransport(handler)
    cfg = {**request_for(uploaded(api)["id"]), "model": "cloud", "provider_id": pid}
    assert wait_for(api, submit(api, cfg))["status"] == "failed"
    assert len(seen) == 2 and seen[0] == seen[1]
    assert api.get(URL).json()["metrics"]["charged_minor"] == 0


@pytest.mark.parametrize(
    "size,expected",
    [
        ((1080, 1920), "864x1536"),
        ((1080, 1350), "1024x1280"),
        ((1080, 1080), "1024x1024"),
    ],
)
def test_official_image_request_respects_social_crop(size, expected):
    from app.cloud import openai_size

    config = SimpleNamespace(url="https://api.openai.com/v1", image_model="gpt-image-2")
    assert openai_size(config, *size) == expected
    config.url = "https://example.com/v1"
    assert openai_size(config, *size) == (
        "1024x1024" if size[0] == size[1] else "1024x1536"
    )


def test_retry_after_blocks_next_sku_from_hitting_hot_provider(api, app):
    primary = create(api)["id"]
    fallback = create(api, GEMINI)["id"]
    save(api, routes=[route(primary, fallback), route(fallback)], retries=1)
    seen = []

    def send(req):
        seen.append(req.url.host)
        if req.url.host == "api.openai.com":
            return httpx.Response(429, headers={"Retry-After": "90"})
        part = {"inlineData": {"data": base64.b64encode(image_bytes()).decode()}}
        return httpx.Response(
            200, json={"candidates": [{"content": {"parts": [part]}}]}
        )

    app.state.store.provider_transport = httpx.MockTransport(send)
    cfg = {**request_for(uploaded(api)["id"]), "model": "cloud", "provider_id": primary}
    for key in ["sku-first", "sku-next"]:
        assert wait_for(api, submit(api, cfg, key))["status"] == "succeeded"
    assert seen == ["api.openai.com"] + ["generativelanguage.googleapis.com"] * 2
    m = api.get(URL).json()["metrics"]
    assert (m["switched"], m["retried"], m["calls"]) == (2, 1, 3)
