import pytest
from fastapi.testclient import TestClient


def test_normalize_only_fullwidth_image_references():
    from app.schemas import References

    refs = References(asset_ids=["a" * 32, "b" * 32], description="规格２ @图２ 与 @图1")
    assert refs.description == "规格２ @图2 与 @图1"


@pytest.mark.parametrize("number", ["０", "３", "０1", "1２", "٢", "𝟙", "1٢"])
def test_reject_invalid_image_references(number):
    from app.schemas import References

    with pytest.raises(ValueError, match="引用"):
        References(asset_ids=["a" * 32, "b" * 32], description="@图" + number)


def test_empty_comparison_requires_facts():
    from app.schemas import Create

    with pytest.raises(ValueError, match="对比依据"):
        Create.model_validate(
            {
                "asset_ids": ["a" * 32],
                "description": "",
                "model": "local",
                "dimensions": "",
                "brand": {
                    "color": "auto",
                    "font": "智能字体",
                    "platform": "TikTok",
                    "country": "美国",
                    "language": "英语",
                    "notes": "",
                },
                "settings": {
                    "counts": {"comparison": 1},
                    "layouts": {},
                    "ratio": "1:1",
                    "quality": "1K",
                    "aplus": {"mode": "new", "types": [], "modules": [], "counts": {}},
                },
            }
        )


def test_standalone_routes_expose_only_the_built_interface(tmp_path, monkeypatch):
    from app.local import standalone

    for key in ["DATABASE_URL", "REDIS_URL", "CLOUD_KEY"]:
        monkeypatch.delenv("MEDIA_" + key, raising=False)
    monkeypatch.setenv("MEDIA_DATA_DIR", str(tmp_path / "data"))
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<h1>Studio</h1>", encoding="utf8")
    (dist / "assets" / "bundle.js").write_text("1", encoding="utf8")
    (dist / "hidden.txt").write_text("private", encoding="utf8")
    with TestClient(
        standalone(dist), base_url="http://127.0.0.1", client=("127.0.0.1", 8020)
    ) as client:
        for route in ["/", "/create/product-image-set", "/resources", "/my-creations"]:
            assert "<h1>Studio" in client.get(route).text
        assert client.get("/assets/bundle.js").text == "1"
        assert client.get("/api/media/v1/assets").json()["total"] == 0
        from app.auth import account

        scope = client.get("/api/media/v1/capabilities").json()["draft_scope"]
        client.app.dependency_overrides[account] = lambda: "second"
        other = client.get("/api/media/v1/capabilities").json()["draft_scope"]
        assert other != scope and "second" not in other
        for url in ["/data/studio.db", "/hidden.txt", "/api/media/v1/missing", "/.env"]:
            assert client.get(url).status_code == 404
