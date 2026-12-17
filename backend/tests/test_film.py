import subprocess
import time

import imageio_ffmpeg
import pytest
from app import assets, film
from app.auth import account
from app.storage import Store
from fastapi import FastAPI
from test_studio import API, image_bytes, local_client

ROOT = API + "/films"


@pytest.fixture()
def films(tmp_path, monkeypatch):
    monkeypatch.setenv("MEDIA_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("MEDIA_DATABASE_URL", raising=False)
    app = FastAPI()
    app.state.store = store = Store()
    app.include_router(assets.router, prefix=API)
    app.include_router(film.router, prefix=API)
    store.initialize()
    app.state.film = film.FilmQueue(store)
    with local_client(app) as client:
        yield client
    app.state.film.close()
    store.engine.dispose()


def photo(client):
    response = client.post(
        API + "/assets",
        files={"file": ("a.png", image_bytes(size=(400, 450)), "image/png")},
    )
    return response.json()["id"]


def clip(client, tmp, voiced=False):
    dest = tmp / "test.mp4"
    cmd = [
        imageio_ffmpeg.get_ffmpeg_exe(),
        "-y",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=black:s=640x360:d=1.2[x];color=white:s=640x360:d=1.8[y];[x][y]concat=n=2",
    ]
    if voiced:
        cmd += ["-f", "lavfi", "-i", "sine=d=3", "-c:a", "aac"]
    subprocess.run(cmd + ["-c:v", "libx264", str(dest)], check=True)
    response = client.post(
        ROOT + "/upload", files={"file": ("a.mp4", dest.read_bytes(), "video/mp4")}
    )
    assert response.status_code == 200, response.text
    return response.json()


def render(client, key="first", **config):
    res = client.post(
        ROOT, json={"version": 1, **config}, headers={"Idempotency-Key": key}
    )
    assert res.status_code == 200, res.text
    item = res.json()
    for _ in range(300):
        item = client.get(ROOT + "/" + item["id"]).json()
        if item["status"] in ("succeeded", "failed"):
            break
        time.sleep(0.1)
    assert item["status"] == "succeeded", item
    assert b"ftyp" in client.get(item["url"]).content[:16]
    return item


def test_bad_file_and_version(films):
    bad = films.post(
        ROOT + "/upload", files={"file": ("a.mp4", b"#EXTM3U", "video/mp4")}
    )
    assert bad.status_code == 422
    caps = films.get(ROOT + "/capabilities").json()
    assert caps["models"]["flash"]["images"] == 10
    for config, status in [
        ({"version": 0, "tool": "video-creation", "images": [photo(films)]}, 409),
        ({"version": 1, "tool": "video-merge", "clips": []}, 422),
        ({"version": 1, "tool": "product-video-pro", "images": [photo(films)]}, 422),
        (
            {
                "version": 1,
                "tool": "video-creation",
                "model": "flash",
                "images": [photo(films)] * 11,
            },
            422,
        ),
    ]:
        response = films.post(ROOT, json=config, headers={"Idempotency-Key": "a"})
        assert response.status_code == status


def test_merge_normalizes_audio_and_private_history(films, tmp_path):
    first = clip(films, tmp_path)
    second = clip(films, tmp_path, True)
    assert not first["audio"] and second["audio"]
    config = {"tool": "video-merge", "clips": [first["id"], second["id"]]}
    item = render(films, **config)
    path = films.app.state.store.existing(item["id"])
    video = imageio_ffmpeg.read_frames(str(path))
    metadata = next(video)
    video.close()
    assert metadata["size"] == (1280, 720)
    assert metadata["duration"] == pytest.approx(6, abs=0.12)
    assert metadata["audio_codec"] == "aac"
    assert films.get(ROOT).json()["total"] == 1
    films.app.dependency_overrides[account] = lambda: "guest"
    assert films.get(ROOT).json()["total"] == 0
    for url in (first["url"], item["url"], ROOT + "/" + item["id"]):
        assert films.get(url).status_code == 404
    assert (
        films.post(
            ROOT, json={"version": 1, **config}, headers={"Idempotency-Key": "first"}
        ).status_code
        == 404
    )


@pytest.mark.parametrize(
    "tool", ["video-creation", "product-video-pro", "video-replica", "video-editing"]
)
def test_output_and_replay(films, tmp_path, tool):
    config = {
        "tool": tool,
        "audio": False,
        "ratio": "1:1",
        "script": "商品细节",
        "duration": 5,
    }
    if tool != "video-editing":
        config["images"] = [photo(films)]
    if tool == "product-video-pro":
        config.update(name="杯子", shots=["开场", "细节"])
    if tool in ("video-replica", "video-editing"):
        config.update(clips=[clip(films, tmp_path)["id"]], rights=True)
    if tool == "video-editing":
        config.update(start=0.5, end=1.5, effect="warm")
    item = render(films, **config)
    if tool == "video-replica":
        assert item["cuts"] == pytest.approx([1.2], abs=0.15)
    video = imageio_ffmpeg.read_frames(str(films.app.state.store.existing(item["id"])))
    metadata = next(video)
    video.close()
    assert metadata["size"] == (720, 720)
    assert not metadata.get("audio_codec")
    assert metadata["duration"] == pytest.approx(
        {"video-editing": 1, "video-replica": 3}.get(tool, 5), abs=0.05
    )
    assert render(films, **config)["id"] == item["id"]


@pytest.mark.parametrize("custom", [False, True])
def test_music_bed_and_uploaded_audio(films, tmp_path, custom):
    sounds = []
    if custom:
        path = tmp_path / "song.wav"
        subprocess.run(
            [
                imageio_ffmpeg.get_ffmpeg_exe(),
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "sine=d=2",
                str(path),
            ],
            check=True,
        )
        res = films.post(
            ROOT + "/upload",
            files={"file": ("song.wav", path.read_bytes(), "audio/wav")},
        )
        assert res.status_code == 200, res.text
        sounds = [res.json()["id"]]
    item = render(
        films,
        tool="video-creation",
        images=[photo(films)],
        sounds=sounds,
        duration=3,
        ratio="1:1",
    )
    video = imageio_ffmpeg.read_frames(str(films.app.state.store.existing(item["id"])))
    metadata = next(video)
    video.close()
    assert metadata["audio_codec"] == "aac"
    assert metadata["duration"] == pytest.approx(3, abs=0.1)


def test_private_replica_notes_do_not_appear_as_captions():
    from app.film_encode import captions

    recipe = film.Recipe(tool="video-replica", version=1, facts="内部投放备注")
    assert captions(recipe.model_dump()) == []
    recipe.script = "对外字幕"
    assert captions(recipe.model_dump()) == ["对外字幕"]


def test_recut_only_changes_requested_shot(films):
    image = photo(films)
    first = {
        "tool": "product-video-pro",
        "images": [image],
        "duration": 3,
        "name": "商品",
        "shots": ["开头", "结尾"],
        "ratio": "1:1",
        "audio": False,
    }
    render(films, **first)
    root = films.app.state.store.root / "film_shots"
    before = {p.name: p.stat().st_mtime_ns for p in root.glob("*.mp4")}
    assert len(before) == 2
    render(films, key="second", **{**first, "shots": ["开头", "新结尾"]})
    after = {p.name: p.stat().st_mtime_ns for p in root.glob("*.mp4")}
    assert len(after) == 3
    assert before.items() <= after.items()
