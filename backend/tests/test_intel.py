import io
import json
from functools import partial

import httpx
import pytest
from app import assets, ops, providers
from app.auth import account
from app.cloud import Cloud
from app.storage import Asset, Base, Store
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import Workbook
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool


@pytest.fixture
def client(tmp_path, monkeypatch):
    from app import intel

    for key in ("MEDIA_DATABASE_URL", "MEDIA_CLOUD_KEY", "MEDIA_PROVIDER_KEY"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("MEDIA_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("MEDIA_DATABASE_URL", "sqlite://")
    monkeypatch.setattr(
        "app.storage.create_engine",
        partial(
            create_engine,
            poolclass=StaticPool,
            connect_args={"check_same_thread": False},
        ),
    )
    app = FastAPI()
    for module in (intel, assets, providers, ops):
        app.include_router(module.router)
    app.dependency_overrides[account] = lambda: "a"
    store = app.state.store = Store()
    Base.metadata.create_all(
        store.engine,
        tables=[
            model.__table__
            for model in (Asset, providers.Provider, ops.Product, intel.IntelHistory)
        ],
    )
    app.state.cloud = Cloud()
    store.provider_transport = httpx.MockTransport(
        lambda request: pytest.fail("Unexpected network")
    )
    with TestClient(app) as c:
        yield c
    store.engine.dispose()


def run(c, tool, **params):
    r = c.post("/intel/run", json=dict(tool=tool, **params))
    assert r.status_code == 200, r.text
    return r.json()


def test_local_language_and_diagnosis(client):
    translation = run(client, "translate", body="不锈钢 保温杯 500 ml", language="英语")
    assert "stainless steel" in translation["text"].lower()
    assert "500 ml" in translation["text"]
    assert "中文" in translation["notes"]
    optimized = run(
        client, "selling", body="1. 轻便\n2. 轻便\n3. 双层", keywords="随行杯"
    )
    assert optimized["text"].count("轻便") == 1
    diagnosis = run(
        client, "listing", body="Bottle Bottle!\nSteel\n500 ml", keywords="Steel,Travel"
    )
    assert "Travel" in diagnosis["text"] and "/100" in diagnosis["text"]
    copy = run(
        client,
        "copy",
        title="随行杯",
        body="轻便\n双层",
        competitors=["50 ml competitor"],
    )
    assert "双层" in copy["text"] and "50 ml" not in copy["text"]


@pytest.mark.parametrize(
    "tool,params",
    [
        ("listing", {"body": "  "}),
        ("copy", {"title": "杯", "competitors": ["x"] * 5}),
        ("selling", {"body": "杯" * 3001}),
        ("agent", {"body": "  "}),
        ("patent", {}),
        ("trademark", {"title": "杯"}),
        ("translate", {"body": "x", "engine": "cloud"}),
        ("copy", {"title": "test", "engine": "cloud", "consent": True}),
    ],
)
def test_reject_invalid_or_unconfirmed_without_creating_history(client, tool, params):
    r = client.post("/intel/run", json={"tool": tool, **params})
    assert r.status_code in {422, 503}, r.text
    assert client.get("/intel/history", params={"tool": tool}).json() == []


def test_chat_continuation_is_owned_and_versioned(client):
    first = run(client, "chat", body="双层随行杯")
    second = run(client, "chat", body="精简标题", thread=first["id"], version=1)
    assert "双层随行杯" in second["text"] and len(second["turns"]) == 2
    assert (
        client.post(
            "/intel/run",
            json={"tool": "chat", "body": "retry", "thread": first["id"], "version": 1},
        ).status_code
        == 409
    )
    path = "/intel/history/" + first["id"]
    assert client.get(path).json()["turns"][0]["prompt"] == "双层随行杯"
    assert len(client.get("/intel/history?tool=chat").json()) == 1
    client.app.dependency_overrides[account] = lambda: "b"
    assert client.get(path).status_code == client.delete(path).status_code == 404
    assert client.get("/intel/history?tool=chat").json() == []
    client.app.dependency_overrides[account] = lambda: "a"
    assert client.delete(path).is_success and client.get(path).status_code == 404


def test_agent_video_prompt(client):
    answer = run(client, "agent", body="蓝色水杯", intent="video")
    assert "蓝色水杯" in answer["text"] and "镜头" in answer["text"]


@pytest.mark.parametrize("kind", ["openai", "gemini"])
def test_explicit_provider_with_mock_transport(client, kind):
    data = {
        "name": "provider",
        "kind": kind,
        "base_url": {
            "openai": "https://api.openai.com/v1",
            "gemini": "https://generativelanguage.googleapis.com/v1beta",
        }[kind],
        "model": "text-1",
        "api_key": "secret-for-test",
    }
    engine = client.post("/providers", json=data).json()["id"]

    def handle(req):
        assert "hello" in req.content.decode()
        if kind == "openai":
            return httpx.Response(
                200, json={"choices": [{"message": {"content": "你好"}}]}
            )
        return httpx.Response(
            200, json={"candidates": [{"content": {"parts": [{"text": "你好"}]}}]}
        )

    assert (
        client.post(
            "/intel/run", json={"tool": "translate", "body": "hello", "engine": engine}
        ).status_code
        == 422
    )
    client.app.state.store.provider_transport = httpx.MockTransport(handle)
    response = run(client, "translate", body="hello", engine=engine, consent=True)
    assert response["text"] == "你好" and "secret-for-test" not in str(response)


def photo(c, name, color):
    b = io.BytesIO()
    Image.new("RGB", (50, 50), color).save(b, "PNG")
    return c.post("/assets", files={"file": (name, b.getvalue(), "image/png")}).json()[
        "id"
    ]


def test_image_comparison_ranking_and_scope(client):
    source = photo(client, "cup.png", "red")
    similar = photo(client, "red.png", "red")
    other = photo(client, "blue.png", "blue")
    report = run(client, "copyright", asset=source, refs=[other, similar])
    assert report["matches"][0]["id"] == similar
    assert report["matches"][0]["score"] == 100 > report["matches"][1]["score"]
    assert "未" in report["notes"]
    report = run(client, "image-mark", asset=source, body="Acme", terms="ACME")
    assert "ACME" in report["text"]
    client.app.dependency_overrides[account] = lambda: "b"
    assert (
        client.post(
            "/intel/run", json={"tool": "patent", "asset": source, "refs": [other]}
        ).status_code
        == 404
    )


def test_normalized_mark_hits_and_word_boundaries(client):
    report = run(client, "trademark", title="ＡＣＭＥ ACMEson", terms="Acme\nSon")
    assert report["hits"] == ["Acme"]
    assert "未" in report["notes"]


def batch(c, tool, data, ext="csv", **params):
    return c.post(
        "/intel/batch",
        data={"params": json.dumps(dict(tool=tool, name="test", **params))},
        files={"file": ("items." + ext, data)},
    )


def test_copy_batch_counts_nonempty_rows_and_tracks_invalid_inputs(client):
    b = batch(
        client,
        "batch-copy",
        "sku,title,body,keywords\n\nA,Hat,Red,Acme\n,,,\nB,,,\n",
        terms="Acme",
        check=True,
    )
    assert b.status_code == 200, b.text
    report = b.json()
    assert report["total"] == 2 and report["status"] == "partial"
    assert report["rows"][0]["hits"] == ["Acme"]
    assert report["rows"][1]["error"] and report["rows"][1]["row"] == 5
    assert client.get("/intel/history/" + report["id"]).json()["rows"] == report["rows"]
    assert "rows" not in client.get("/intel/history?tool=batch-copy").json()[0]
    assert batch(client, "batch-copy", "title\n" + "a\n" * 5001).status_code == 413


def test_risk_excel_and_200_cap(client):
    book = Workbook()
    book.active.append(["标题"])
    book.active.append(["Test A"])
    blob = io.BytesIO()
    book.save(blob)
    report = batch(client, "batch-risk", blob.getvalue(), "xlsx", terms="Test")
    assert report.json()["rows"][0]["hits"] == ["Test"]
    assert (
        batch(client, "batch-risk", "title\n" + "a\n" * 201, terms="Test").status_code
        == 413
    )
    book.active.append(["=1+1"])
    book.save(blob := io.BytesIO())
    assert (
        batch(client, "batch-risk", blob.getvalue(), "xlsx", terms="Test").status_code
        == 422
    )


def test_image_batch_resolves_by_asset_name(client):
    photo(client, "a.png", "green")
    b = photo(client, "b.png", "yellow")
    report = batch(
        client, "batch-risk", "asset\na.png\nmissing.png\n", mode="image", refs=[b]
    )
    assert report.json()["rows"][0]["matches"][0]["id"] == b
    assert report.json()["rows"][1]["error"]


def test_local_asin(client):
    product = {
        "asin": "A123456789",
        "title": "Red bottle",
        "price": 1.0,
        "info": {"description": "Portable"},
    }
    assert client.post("/ops/products", json=product).is_success
    url = "/intel/product?q=https://www.amazon.com/dp/a123456789/"
    assert client.get(url).json()["body"] == "Portable"
    assert (
        client.get("/intel/product?q=http://localhost/dp/A123456789").status_code == 422
    )
    client.app.dependency_overrides[account] = lambda: "b"
    assert client.get(url).status_code == 404


def test_empty_bullet_lines_do_not_crash_writer(client):
    assert (
        client.post("/intel/run", json={"tool": "copy", "body": "。；。"}).status_code
        == 422
    )


def test_writer_preserves_decimal_and_grouped_measurements(client):
    result = run(
        client, "selling", body="1.5 L 容量\n1,000 ml，宽口", instructions="精简"
    )
    assert "1.5 L" in result["text"]
    assert "1,000 ml" in result["text"]


def test_chat_command_not_inserted_into_facts(client):
    reply = run(client, "chat", body="翻译 不锈钢水瓶")
    assert "stainless steel" in reply["text"] and "water bottle" in reply["text"]
    summary = run(client, "chat", body="整理卖点 双层杯\n可折叠手柄")
    assert "整理卖点" not in summary["text"]
    assert "可折叠手柄" in summary["text"]


def test_social_copy_avoids_duplicate_heading(client):
    answer = run(client, "copy", body="折叠杯\n双层", platform="TikTok")
    assert answer["text"].count("折叠杯") == 1


def test_prior_agent_context_does_not_replace_new_instructions(client):
    first = run(client, "agent", body="蓝色杯子" * 400)
    result = run(client, "agent", body="冷色背景", thread=first["id"], version=1)
    assert "冷色背景" in result["text"]


@pytest.mark.parametrize("kind", ["openai", "gemini"])
def test_image_ocr_requires_destination_confirmation_and_never_retries(client, kind):
    image = photo(client, "private-picture.png", "red")
    url = {
        "openai": "https://api.openai.com/v1",
        "gemini": "https://generativelanguage.googleapis.com/v1beta",
    }[kind]
    provider = client.post(
        "/providers",
        json={
            "name": "test",
            "kind": kind,
            "base_url": url,
            "model": "vision-1",
            "api_key": "test-only-secret",
        },
    ).json()
    body = {
        "asset": image,
        "provider_id": provider["id"],
        "target": url,
        "model": "vision-1",
        "consent": True,
    }
    path = "/intel/ocr"
    assert client.post(path, json={**body, "consent": False}).status_code == 422
    assert (
        client.post(
            path, json={**body, "target": "https://invalid.example"}
        ).status_code
        == 409
    )
    client.app.dependency_overrides[account] = lambda: "b"
    assert client.post(path, json=body).status_code == 404
    client.app.dependency_overrides[account] = lambda: "a"
    calls = []

    def handle(req):
        calls.append(req.url)
        assert b"private-picture" not in req.content
        if len(calls) > 1:
            return httpx.Response(429)
        data = json.loads(req.content)
        if kind == "openai":
            assert data["messages"][0]["content"][1]["image_url"]["url"].startswith(
                "data:image/jpeg;base64,"
            )
            return httpx.Response(
                200, json={"choices": [{"message": {"content": "ACME\n500ml"}}]}
            )
        assert data["contents"][0]["parts"][1]["inlineData"]["mimeType"] == "image/jpeg"
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "ACME\n500ml"}]}}]},
        )

    client.app.state.store.provider_transport = httpx.MockTransport(handle)
    assert client.post(path, json=body).json()["text"] == "ACME\n500ml"
    assert client.post(path, json=body).status_code == 502
    assert len(calls) == 2
    client.delete("/assets/" + image)
    assert client.post(path, json=body).status_code == 404


def test_preview_and_reviewed_batch_do_not_send_images(client):
    image = photo(client, "cup.png", "green")
    sheet = "sku,asset,body\nA,cup.png,ACNF\n\nB,missing.png,\n"
    preview = client.post("/intel/image-inputs", files={"file": ("rows.csv", sheet)})
    assert preview.status_code == 200
    items = preview.json()
    assert items[0]["asset"] == image and items[0]["body"] == "ACNF"
    assert items[1]["asset"] is None and items[1]["row"] == 4
    items[0]["body"] = "ACME"
    data = {
        "params": {
            "tool": "batch-risk",
            "mode": "image",
            "terms": "Acme",
            "name": "OCR review",
        },
        "items": items,
    }
    result = client.post("/intel/image-check", json=data)
    assert result.is_success, result.text
    report = result.json()
    assert report["rows"][0]["hits"] == ["Acme"] and "ACME" in report["rows"][0]["text"]
    assert report["rows"][1]["error"] and report["status"] == "partial"
    assert (
        client.post(
            "/intel/image-check", json={**data, "items": [items[0]] * 201}
        ).status_code
        == 422
    )
    assert (
        client.post(
            "/intel/image-inputs",
            files={"file": ("rows.csv", "asset\n" + "cup.png\n" * 201)},
        ).status_code
        == 413
    )
