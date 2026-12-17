"""Batch video uses a private temporary store, local FFmpeg and in-process HTTP."""

import base64
import io
import json
import re

import httpx
import pytest
from app.batch_video import encode_ai
from app.batches import Batch, Unit
from app.cloud import ProviderError
from app.dispatch import AdmissionStopped, Policy, Route, Settings, report
from app.film_encode import ffmpeg, input_file
from app.plans import BY_ID
from app.providers import ProviderCreate, create_provider
from app.storage import API, Asset, Store, new_id, utcnow
from fastapi import HTTPException
from PIL import Image
from test_production import prepare, production, run, wait
from test_providers import GEMINI, SECRET, create

pytest_plugins = ["test_studio"]
MODEL = "gemini-omni-1.2-flash"


@pytest.fixture
def batch(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDIA_DATABASE_URL", "sqlite://")
    monkeypatch.delenv("MEDIA_PROVIDER_KEY", raising=False)
    monkeypatch.setenv("MEDIA_DATA_DIR", str(tmp_path))
    store = Store()
    store.initialize()
    store.provider_transport = httpx.MockTransport(
        lambda req: pytest.fail("Unexpected outbound request")
    )
    ids = []
    with store.session.begin() as db:
        for index in range(7):
            fid = new_id()
            ids.append(fid)
            with Image.new("RGB", (256, 256), (index * 30, 0, 0)) as image:
                image.save(store.path(fid), "JPEG", comment=b"private-comment")
            db.add(
                Asset(
                    id=fid,
                    name="private.jpg",
                    mime="image/jpeg",
                    width=256,
                    height=256,
                    owner="alice",
                )
            )
    with store.session() as db:
        provider = create_provider(
            ProviderCreate(**{**GEMINI, "model": MODEL}), db, store, "alice"
        )
    unit = Unit(
        id=new_id(),
        owner="alice",
        created_at=utcnow(),
        item={
            "ordered_assets": ids,
            "product_version": "sku-513",
            "name": "红杯",
            "facts": "图案见 @图２",
            "dimensions": "18cm",
            "locale": "ja-JP",
            "market": "JP",
        },
    )
    config = {
        "video": {
            "variants": 4,
            "duration_sec": 15,
            "generated_clip_sec": 15,
            "provider_id": provider.id,
            "authorize_cloud": True,
            "prompt": "清晨柔光",
        },
        "production": {"music": True},
    }
    yield store, unit, config
    store.engine.dispose()


def render(batch, variant=0, profile=None):
    store, unit, config = batch
    profile = profile or BY_ID["ig_reels"]
    key = f"{unit.id}-{profile['id']}-video-{variant + 1}"
    path = store.path(new_id())
    encode_ai(store, unit, config, profile, variant, path, key)
    return path


def test_video_request_is_private_localized_and_varied(batch):
    store, _, _ = batch
    requests = []

    def reject(request):
        requests.append(request)
        return httpx.Response(403, json={"error": SECRET})

    store.provider_transport = httpx.MockTransport(reject)
    prompts = set()
    for variant in range(4):
        with pytest.raises(ProviderError) as exc:
            render(batch, variant)
        assert SECRET not in str(exc.value)
        assert len(requests) == variant + 1
        request = requests[-1]
        assert request.method == "POST"
        assert str(request.url) == GEMINI["base_url"] + "/interactions"
        body = json.loads(request.content)
        assert body["model"] == MODEL and body["store"] is False
        assert body["response_format"] == {
            "type": "video",
            "duration": "15s",
            "aspect_ratio": "9:16",
            "resolution": "1080p",
        }
        *images, text = body["input"]
        assert len(images) == 6
        for index, part in enumerate(images):
            raw = base64.b64decode(part["data"])
            assert b"private-comment" not in raw
            with Image.open(io.BytesIO(raw)) as im:
                assert im.format == "JPEG"
                assert abs(im.getpixel((0, 0))[0] - 30 * index) <= 3
        prompt = text["text"]
        assert all(
            field in prompt
            for field in (
                "sku-513",
                "红杯",
                "图案见 @图2",
                "18cm",
                "ja-JP",
                "instagram",
                "reels",
                "清晨柔光",
            )
        )
        assert "private.jpg" not in prompt
        prompts.add(re.sub(r"\d", "", prompt))
    assert len(prompts) == 4


@pytest.mark.parametrize(
    "delta",
    [
        {"authorize_cloud": False},
        {"authorize_cloud": "true"},
        {"provider_id": None},
        {"duration_sec": 14},
        {"generated_clip_sec": 8},
        {"prompt": "x" * 601},
        {"prompt": "@图7"},
    ],
)
def test_bad_video_settings_cannot_spend(batch, delta):
    batch[2]["video"].update(delta)
    with pytest.raises(ProviderError):
        render(batch)


def test_unsupported_profile_cannot_spend(batch):
    with pytest.raises(ProviderError):
        render(batch, profile={**BY_ID["tt_video"], "fps": 25})


def test_other_owners_photo_cannot_be_sent(batch):
    store, unit, _ = batch
    with store.session.begin() as db:
        db.get(Asset, unit.item["ordered_assets"][1]).owner = "other"
    with pytest.raises(HTTPException) as exc:
        render(batch)
    assert exc.value.status_code == 404


def source_clip(store, sound, seconds=15):
    source = store.root / "fixture.mp4"
    args = ["-f", "lavfi", "-i", f"color=red:s=144x256:r=20:d={seconds}"]
    if sound:
        args.extend(["-f", "lavfi", "-i", "sine=frequency=440:duration=15"])
    ffmpeg(
        [
            *args,
            "-metadata",
            "title=private-title",
            "-threads",
            "2",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(source),
        ]
    )
    return source.read_bytes()


def respond(store, part, *, rate_limit=False):
    sent = []

    def handler(request):
        sent.append(request)
        if rate_limit and len(sent) == 1:
            return httpx.Response(429)
        if part == "timeout":
            raise httpx.ReadTimeout(SECRET)
        return httpx.Response(
            200,
            json={
                "model": MODEL,
                "status": "completed",
                "steps": [{"type": "model_output", "content": [part]}],
            },
        )

    store.provider_transport = httpx.MockTransport(handler)
    return sent


def video_part(raw):
    return {
        "type": "video",
        "mime_type": "video/mp4",
        "data": base64.b64encode(raw).decode(),
    }


@pytest.mark.parametrize(
    ("profile", "sound", "music"),
    [("tt_video", False, True), ("ig_reels", True, False), ("fb_reels", True, True)],
)
def test_delivers_only_normalized_profile(batch, profile, sound, music):
    store, _, config = batch
    config["production"]["music"] = music
    raw = source_clip(store, sound)
    calls = respond(store, video_part(raw))
    before = set(store.root.iterdir())
    result = render(batch, profile=BY_ID[profile])
    assert len(calls) == 1
    assert set(store.root.iterdir()) - before == {result}
    assert b"private-title" not in result.read_bytes()
    report = ffmpeg(
        ["-xerror", *input_file(result), "-af", "volumedetect", "-f", "null", "-"],
        info=True,
    )
    metadata = report.split("Stream mapping:")[0]
    for marker in [
        "h264",
        "yuv420p",
        "1080x1920",
        "30 fps",
        "aac",
        "48000 Hz",
        "stereo",
        "00:00:15.00",
    ]:
        assert marker in metadata
    assert re.search(r"frame=\s*450\b", report)
    peak = float(re.search(r"max_volume: ([-\d.]+) dB", report)[1])
    assert (peak > -40) == (sound and music)


@pytest.mark.parametrize(
    "fault", ["timeout", "external", "corrupt", "short", "only_audio_full_length"]
)
def test_ambiguous_or_incomplete_result_cannot_be_resent_or_delivered(
    batch, fault, caplog
):
    store, _, _ = batch
    if fault == "timeout":
        part = "timeout"
    elif fault == "external":
        part = {
            "type": "video",
            "mime_type": "video/mp4",
            "uri": f"https://example.org/{SECRET}",
        }
    elif fault == "corrupt":
        part = video_part(b"\x00\x00\x00\x10ftyp" + SECRET.encode() * 50)
    else:
        part = video_part(
            source_clip(store, fault == "only_audio_full_length", seconds=2)
        )
    calls = respond(store, part)
    before = set(store.root.iterdir())
    with pytest.raises(ProviderError) as exc:
        render(batch)
    assert len(calls) == 1
    assert "核对" in str(exc.value)
    assert SECRET not in str(exc.value) + caplog.text
    assert set(store.root.iterdir()) == before


def test_ambiguous_call_is_charged_once_to_correct_sku_slot(batch):
    store, unit, config = batch
    price = Route(
        kind="video", provider_id=config["video"]["provider_id"], price_minor=35
    )
    policy = Policy(revision=1, daily_minor=35, retries=3, routes=[price])
    with store.session.begin() as db:
        db.add(Settings(owner=unit.owner, data=policy.model_dump()))
    unit.created_at = utcnow()
    calls = respond(store, "timeout")
    with pytest.raises(ProviderError):
        render(batch)
    with pytest.raises(ProviderError):
        render(batch)
    with pytest.raises(ProviderError, match="预算"):
        render(batch, 1)
    assert len(calls) == 1
    with store.session() as db:
        summary = report(db, "alice")
    assert summary["metrics"]["charged_minor"] == 35
    assert summary["metrics"]["blocked"] == 1
    assert {(e["task"], e["kind"], e["state"]) for e in summary["events"]} == {
        (f"{unit.id}-ig_reels-video-1", "video", "uncertain"),
        (f"{unit.id}-ig_reels-video-2", "video", "blocked"),
    }


def test_cancelled_batch_cannot_reach_provider(batch):
    store, unit, config = batch
    unit.batch_id = new_id()
    with store.session.begin() as db:
        db.add(
            Batch(
                id=unit.batch_id,
                owner=unit.owner,
                key=new_id(),
                plan_id=new_id(),
                status="cancelled",
                config=config,
                total=4,
                targets=1,
                sku_count=1,
            )
        )
    calls = respond(store, "timeout")
    with pytest.raises(AdmissionStopped):
        render(batch)
    assert not calls


def test_batch_delivers_one_video_after_safe_switch(api, monkeypatch):
    monkeypatch.delenv("MEDIA_PROVIDER_KEY", raising=False)
    store = api.app.state.store
    calls = respond(store, video_part(source_clip(store, False)), rate_limit=True)
    settings = {**GEMINI, "model": MODEL}
    primary = create(api, settings)["id"]
    backup = create(api, {**settings, "name": "备用", "api_key": "test-backup-key"})[
        "id"
    ]
    policy = Policy(
        daily_minor=30,
        retries=1,
        routes=[
            Route(
                kind="video", provider_id=primary, price_minor=20, fallback_ids=[backup]
            ),
            Route(kind="video", provider_id=backup, price_minor=30),
        ],
    )
    api.put(API + "/dispatch", json=policy.model_dump()).raise_for_status()
    data = production(api)
    data.update(
        image_counts={},
        profiles=["tt_video"],
        video={
            "provider_id": primary,
            "authorize_cloud": True,
            "variants": 1,
            "duration_sec": 15,
            "generated_clip_sec": 15,
        },
    )
    plan = prepare(api, data)
    assert plan["confirmed_calls"] == 1
    batch_id = run(api, plan)["id"]
    assert wait(api, batch_id)["status"] == "succeeded"
    assert run(api, plan)["id"] == batch_id
    files = api.get(f"{API}/batches/{batch_id}/files").json()["items"]
    assert len(files) == 1 and files[0]["profile"] == "tt_video"
    assert api.get(files[0]["url"]).content[4:8] == b"ftyp"
    assert [req.headers["x-goog-api-key"] for req in calls] == [
        SECRET,
        "test-backup-key",
    ]
    metrics = api.get(API + "/dispatch").json()["metrics"]
    assert metrics["switched"] == 1 and metrics["charged_minor"] == 30
