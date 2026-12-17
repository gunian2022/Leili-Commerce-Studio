"""Exercise the HTTP API and real image clients against local mock responses only."""

import base64
import io
import json
import socket

import httpx
import pytest
from app.auth import account
from app.cloud import ProviderError
from app.providers import Provider, resolve_provider, router
from app.render import Canvas
from app.schemas import Create
from app.storage import API, Store
from cryptography.fernet import Fernet
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from PIL import Image
from test_studio import request_for

PATH = API + "/providers"
SECRET = "private-key-for-testing-only"
OPENAI = {
    "name": "商品主图",
    "kind": "openai",
    "base_url": "https://api.openai.com/v1",
    "model": "gpt-image-2",
    "api_key": SECRET,
}
GEMINI = {
    "name": "场景图",
    "kind": "gemini",
    "base_url": "https://generativelanguage.googleapis.com/v1beta",
    "model": "gemini-3.1-flash-image",
    "api_key": SECRET,
}


@pytest.fixture
def api(tmp_path, monkeypatch):
    for variable in ["DATABASE_URL", "PROVIDER_KEY", "PROVIDER_ALLOWED_HOSTS"]:
        monkeypatch.delenv("MEDIA_" + variable, raising=False)
    monkeypatch.setenv("MEDIA_DATA_DIR", str(tmp_path))
    app = FastAPI()
    app.include_router(router, prefix=API)
    app.dependency_overrides[account] = lambda: "alice"
    store = app.state.store = Store()
    store.provider_transport = httpx.MockTransport(
        lambda req: pytest.fail("Unexpected outbound request")
    )
    Provider.__table__.create(store.engine)
    with TestClient(app) as client:
        yield client
    store.engine.dispose()


def create(api, provider=OPENAI):
    response = api.post(PATH, json=provider)
    assert response.status_code == 201, response.text
    assert SECRET not in response.text
    assert set(response.json()) == {"name", "model", "base_url", "kind", "id"}
    return response.json()


def resolve(api, provider_id, owner="alice"):
    store = api.app.state.store
    with store.session() as db:
        return resolve_provider(db, store, owner, provider_id)


def test_separate_immutable_records_and_private_keys(api, tmp_path, caplog):
    first, second = create(api), create(api, GEMINI)
    assert first["id"] != second["id"]
    assert api.get(PATH).json() == [second, first]
    url = PATH + "/" + first["id"]
    assert api.put(url, json=GEMINI).status_code == 405
    assert SECRET not in caplog.text
    assert all(SECRET.encode() not in p.read_bytes() for p in tmp_path.iterdir() if p.is_file())

    api.app.dependency_overrides[account] = lambda: "bob"
    assert api.get(PATH).json() == []
    assert api.delete(url).status_code == api.post(url + "/test").status_code == 404
    with pytest.raises(HTTPException) as missing:
        resolve(api, first["id"], "bob")
    assert missing.value.status_code == 404

    api.app.dependency_overrides[account] = lambda: "alice"
    assert api.delete(url).json() == {"deleted": True}
    assert api.get(PATH).json() == [second]
    with pytest.raises(HTTPException) as missing:
        resolve(api, first["id"])
    assert missing.value.status_code == 404


def test_configured_key_takes_precedence_and_does_not_fall_back(api, tmp_path, monkeypatch):
    key = Fernet.generate_key().decode()
    monkeypatch.setenv("MEDIA_PROVIDER_KEY", key)
    info = create(api)
    assert not (tmp_path / ".providers.key").exists()
    monkeypatch.setenv("MEDIA_PROVIDER_KEY", Fernet.generate_key().decode())
    with pytest.raises(HTTPException) as error:
        resolve(api, info["id"])
    assert error.value.status_code == 503
    assert key not in error.value.detail
    monkeypatch.setenv("MEDIA_PROVIDER_KEY", key)
    assert resolve(api, info["id"]).image_model == OPENAI["model"]


def test_config_names_disambiguate_destinations_only_within_one_account(api):
    info = create(api)
    duplicate = dict(OPENAI, name=" " + info["name"], api_key="another-key")
    assert api.post(PATH, json=duplicate).status_code == 409
    assert api.get(PATH).json() == [info]
    api.app.dependency_overrides[account] = lambda: "bob"
    assert create(api, duplicate)["id"] != info["id"]


def test_sealed_key_cannot_be_retargeted_in_the_database(api, monkeypatch):
    monkeypatch.setenv("MEDIA_PROVIDER_ALLOWED_HOSTS", "gateway.test")
    info = create(api)
    with api.app.state.store.session.begin() as db:
        db.get(Provider, info["id"]).base_url = "https://gateway.test/v1"
    with pytest.raises(HTTPException) as error:
        resolve(api, info["id"])
    assert error.value.status_code == 503


@pytest.mark.parametrize(
    "url",
    [
        "http://api.openai.com/v1",
        "https://api.openai.com.evil.test/v1",
        "https://" + SECRET + "@api.openai.com/v1",
        "https://api.openai.com:8000/v1",
        "https://api.openai.com/v1?key=" + SECRET,
        "https://api.openai.com/v1#fragment",
        "https://api.openai.com/v1/images/edits",
        "https://api.openai.com/v1/%2e%2e",
        "https://api.openai.com\\@evil.test/v1",
        "https://api.openai.com/v1/../v1",
        "https://127.0.0.1/v1",
        "https://[::1]/v1",
        "https://localhost/v1",
        "https://8.8.8.8/v1",
        "https://2130706433/v1",
        "https://gateway.test/v1",
        GEMINI["base_url"],
    ],
)
def test_only_allowed_https_destinations(api, url, monkeypatch):
    monkeypatch.setenv("MEDIA_PROVIDER_ALLOWED_HOSTS", "127.0.0.1,localhost,::1,8.8.8.8,2130706433")
    r = api.post(PATH, json=dict(OPENAI, base_url=url))
    assert r.status_code == 422
    assert SECRET not in r.text


@pytest.mark.parametrize(
    "updates",
    [
        {"model": "../models"},
        {"model": "model?key=" + SECRET},
        {"api_key": SECRET + "\r\ntest:"},
        {"name": " "},
        {"name": SECRET},
        {"api_key": ""},
        {"api_key": [SECRET]},
        {"secret": SECRET},
    ],
)
def test_validation_never_reflects_secrets(api, updates):
    r = api.post(PATH, json=OPENAI | updates)
    assert r.status_code == 422
    assert SECRET not in r.text


def test_custom_domain_is_checked_again_at_use(api, monkeypatch):
    monkeypatch.setenv("MEDIA_PROVIDER_ALLOWED_HOSTS", "gateway.test,second.example")
    info = create(api, dict(OPENAI, base_url="https://gateway.test/tenant/v1/"))
    assert info["base_url"] == "https://gateway.test/tenant/v1"
    assert resolve(api, info["id"]).image_model == OPENAI["model"]
    monkeypatch.delenv("MEDIA_PROVIDER_ALLOWED_HOSTS")
    with pytest.raises(HTTPException):
        resolve(api, info["id"])


@pytest.mark.parametrize("config", [OPENAI, GEMINI])
def test_probe_requests_only_model_metadata_and_hides_upstream_errors(api, config, caplog):
    requests = []

    def handler(req):
        requests.append(req)
        if len(requests) == 1:
            return httpx.Response(200, json={"id": config["model"], "name": "models/" + config["model"]})
        if len(requests) == 2:
            return httpx.Response(401, json={"message": SECRET})
        if len(requests) == 3:
            return httpx.Response(307, headers={"Location": "https://example.org/"})
        return httpx.Response(200, text="login page")

    api.app.state.store.provider_transport = httpx.MockTransport(handler)
    url = PATH + "/" + create(api, config)["id"] + "/test"
    assert api.post(url).json() == {"ok": True}
    for _ in range(3):
        response = api.post(url)
        assert response.status_code == 502
        assert SECRET not in response.text
    assert len(requests) == 4
    for req in requests:
        assert req.method == "GET" and not req.content
        assert str(req.url) == config["base_url"] + "/models/" + config["model"]
        assert_auth(req, config)
    assert SECRET not in caplog.text


def assert_auth(req, config):
    assert SECRET not in str(req.url)
    if config["kind"] == "openai":
        assert req.headers["authorization"] == "Bearer " + SECRET
        assert "x-goog-api-key" not in req.headers
    else:
        assert req.headers["x-goog-api-key"] == SECRET
        assert "authorization" not in req.headers


def test_tls_host_preserved_while_pinning_the_validated_public_address(api, monkeypatch):
    destination = "127.0.0.1"
    calls = []

    def fake_dns(host, port, *args, **kwargs):
        assert host == "api.openai.com"
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (destination, 443))]

    async def fake_network(self, req):
        calls.append((req.url.host, req.headers["Host"], req.extensions["sni_hostname"]))
        return httpx.Response(200, json={"id": OPENAI["model"]})

    api.app.state.store.provider_transport = None
    url = PATH + "/" + create(api)["id"] + "/test"
    monkeypatch.setattr(socket, "getaddrinfo", fake_dns)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", fake_network)
    assert api.post(url).status_code == 502
    assert not calls
    destination = "8.8.8.8"
    assert api.post(url).status_code == 200
    assert calls == [("8.8.8.8", "api.openai.com", "api.openai.com")]


@pytest.fixture
def photo(tmp_path):
    path = tmp_path / "sensitive-name.png"
    Image.new("RGB", (90, 160), "green").save(path)
    return path


def edit(client, photo):
    config = Create.model_validate(dict(request_for("a" * 32), model="cloud"))
    return client.edit(config, [photo], Canvas("scene", (90, 160)), "single-image")


@pytest.mark.parametrize("config", [OPENAI, GEMINI])
def test_image_request_formats_and_decoding(api, config, photo):
    calls = []

    def handler(req):
        calls.append(req)
        data = base64.b64encode(photo.read_bytes()).decode()
        if config["kind"] == "openai":
            return httpx.Response(200, json={"data": [{"b64_json": data}]})
        parts = [
            {"text": "图片已生成。"},
            {"thought": True, "inlineData": {"mimeType": "image/png", "data": "ignore"}},
            {"inlineData": {"mimeType": "image/png", "data": data}},
        ]
        return httpx.Response(200, json={"candidates": [{"content": {"parts": parts}}]})

    api.app.state.store.provider_transport = httpx.MockTransport(handler)
    image = edit(resolve(api, create(api, config)["id"]), photo)
    assert image.size == (90, 160) and image.getpixel((45, 80)) == (0, 128, 0)
    assert len(calls) == 1
    req = calls[0]
    assert_auth(req, config)
    assert req.method == "POST" and photo.name.encode() not in req.content
    assert SECRET.encode() not in req.content
    if config["kind"] == "openai":
        assert str(req.url) == "https://api.openai.com/v1/images/edits"
        assert req.headers["idempotency-key"] == "single-image"
        for field in [b'name="image[]"', b"image/jpeg", b"864x1536", b"gpt-image-2", "保温杯".encode()]:
            assert field in req.content
    else:
        assert str(req.url) == GEMINI["base_url"] + "/models/gemini-3.1-flash-image:generateContent"
        payload = json.loads(req.content)
        settings = payload["generationConfig"]
        assert "IMAGE" in settings["responseModalities"]
        assert settings["imageConfig"]["aspectRatio"] == "9:16"
        text, part = payload["contents"][0]["parts"]
        assert "保温杯" in text["text"]
        blob = part["inlineData"]
        assert blob["mimeType"] == "image/jpeg"
        assert Image.open(io.BytesIO(base64.b64decode(blob["data"]))).format == "JPEG"


@pytest.mark.parametrize("config", [OPENAI, GEMINI])
def test_never_fetch_returned_urls_or_repeat_on_ambiguous_failure(api, config, photo):
    calls = []

    def handler(req):
        calls.append(req)
        if len(calls) == 1:
            return httpx.Response(
                200,
                json={
                    "data": [{"url": "https://example.org/" + SECRET}],
                    "candidates": [{"content": {"parts": [{"text": SECRET}]}}],
                },
            )
        if len(calls) == 2:
            return httpx.Response(302, headers={"Location": "https://example.org"})
        raise httpx.ReadTimeout(SECRET)

    api.app.state.store.provider_transport = httpx.MockTransport(handler)
    client = resolve(api, create(api, config)["id"])
    for i in range(3):
        with pytest.raises(ProviderError) as error:
            edit(client, photo)
        assert SECRET not in str(error.value)
        assert len(calls) == i + 1
