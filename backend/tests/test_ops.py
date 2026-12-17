from test_studio import API, uploaded

pytest_plugins = ["test_studio"]


def test_internal_feedback_is_private_and_reopenable(api, app):
    from app.auth import account

    base = API + "/ops/tickets"
    body = {
        "tool": "video-creation",
        "title": "音频切换",
        "detail": "请检查音量",
        "category": "问题反馈",
    }
    assert api.post(base, json={**body, "title": "   "}).status_code == 422
    ticket = api.post(base, json=body).raise_for_status().json()
    path = base + "/" + ticket["id"]
    assert not ticket["resolved"] and ticket["detail"] == body["detail"]
    assert api.patch(path, json={"resolved": True}).json()["resolved"]
    assert api.get(base, params={"resolved": False}).json()["total"] == 0
    assert not api.patch(path, json={"resolved": False}).json()["resolved"]
    assert api.get(base).json()["total"] == 1
    app.dependency_overrides[account] = lambda: "other"
    assert api.patch(path, json={"resolved": True}).status_code == 404
    assert api.get(base).json()["total"] == 0


def test_monitor(api, app):
    from app.auth import account

    base = API + "/ops"
    assert len(api.get(base + "/regions").json()) > 200
    record = {
        "asin": "0123456789",
        "title": "Orange Bag",
        "price": 11,
        "info": {"asset_id": uploaded(api)["id"]},
    }
    assert api.post(base + "/products", json=record).is_success
    record["price"] = 12
    assert api.post(base + "/products", json=record).is_success
    item = api.get(base + "/products").json()[0]
    assert item["price"] == 12 and item["previous"]["price"] == 11
    assert (
        api.post(
            base + "/similar", json={"asset_id": record["info"]["asset_id"]}
        ).json()[0]["score"]
        == 100
    )
    app.dependency_overrides[account] = lambda: "other"
    assert api.get(base + "/products").json() == []
    assert api.post(base + "/products", json=record).status_code == 404
    assert api.delete(base + "/products/" + item["id"]).status_code == 404


def test_ops_tools(api):
    from app.ops import read_rates

    xml = b'<root><Cube time="2026-01-01"><Cube currency="CNY" rate="7.1"/><Cube currency="USD" rate="1.1"/></Cube></root>'
    assert read_rates(xml)["rates"]["CNY"] == 7.1
    assert (
        api.get(API + "/ops/invite", params={"url": "https://example.com/"}).headers[
            "content-type"
        ]
        == "image/png"
    )
