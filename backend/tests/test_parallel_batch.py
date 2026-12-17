"""Concurrent workers share a real, isolated database. No broker or paid network."""

import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from datetime import timedelta
from queue import Empty, Queue
from threading import Event
from types import SimpleNamespace

import pytest
from app import dispatch, production
from app.batches import Batch, Delivery, Unit
from app.storage import Asset, Store, new_id, utcnow
from PIL import Image
from sqlalchemy import select
from test_production import cloud_setup, prepare
from test_production import production as sample_plan
from test_studio import API, BRAND, HEADER, image_bytes

pytest_plugins = ["test_studio"]


@pytest.fixture
def queue(tmp_path, monkeypatch):
    monkeypatch.delenv("MEDIA_REDIS_URL", raising=False)
    monkeypatch.delenv("MEDIA_DATABASE_URL", raising=False)
    monkeypatch.setenv("MEDIA_DATA_DIR", str(tmp_path))
    store = Store()
    store.initialize()
    yield production.ProductionQueue(store, None)
    store.engine.dispose()


@pytest.fixture
def web_queue(api, app):
    q = app.state.production
    q.close()
    return q


def seed(q, count, *, owner="local", model="local", video=None, copies=1):
    asset = Asset(
        owner=owner,
        id=new_id(),
        name="cup.png",
        mime="image/png",
        width=223,
        height=189,
    )
    q.store.path(asset.id).write_bytes(image_bytes())
    profile = {
        "id": "tt_video" if video else "fb_feed",
        "kind": "video" if video else "image",
        "platform": "tiktok" if video else "facebook",
        "extension": "mp4" if video else "jpg",
        "width": 1080,
        "height": 1920 if video else 1080,
    }
    config = {
        "profiles": [profile],
        "image_counts": {} if video else {"scene": copies},
        "images": 0 if video else count * copies,
        "videos": count * copies if video else 0,
        "video": video,
        "cloud_calls": count * copies
        if model == "cloud" or (video or {}).get("provider_id")
        else 0,
        "production": {
            "title": "test",
            "model": model,
            "provider_id": None,
            "music": False,
            "brand": BRAND,
        },
    }
    batch = Batch(
        owner=owner,
        id=new_id(),
        key=new_id(),
        plan_id=new_id(),
        config=config,
        total=count * copies,
        targets=count,
        sku_count=count,
    )
    units = [
        Unit(
            owner=owner,
            id=new_id(),
            batch_id=batch.id,
            position=i,
            item={
                "name": "cup",
                "product_version": str(i),
                "facts": "",
                "dimensions": "",
                "ordered_assets": [asset.id],
                "market": "US",
                "locale": "en-US",
            },
        )
        for i in range(1, count + 1)
    ]
    with q.store.session.begin() as db:
        db.add_all([asset, batch, *units])
    return batch.id, [u.id for u in units]


def running(q):
    with q.store.session() as db:
        return set(db.scalars(select(Unit.id).filter_by(status="running")))


def test_local_pool_refills_without_waiting_for_slowest_task(queue, monkeypatch):
    monkeypatch.setenv("MEDIA_BATCH_WORKERS", "2")
    q = production.ProductionQueue(queue.store, queue.cloud)
    bid, ids = seed(q, 4)
    gates = {uid: Event() for uid in ids}
    started = Queue()

    def blocked_render(store, cloud, unit, config, fence):
        started.put(unit.id)
        assert gates[unit.id].wait(12)

    monkeypatch.setattr(production, "generate", blocked_render)
    q.thread.start()
    try:
        first = started.get(timeout=3)
        second = started.get(timeout=3)
        assert running(q) == {first, second} == set(ids[:2])
        gates[second].set()
        assert started.get(timeout=3) == ids[2]
        assert running(q) == {first, ids[2]}
        gates[ids[2]].set()
        assert started.get(timeout=3) == ids[3]
    finally:
        for gate in gates.values():
            gate.set()
        q.close()
    with q.store.session() as db:
        assert db.get(Batch, bid).status == "succeeded"


@pytest.mark.parametrize(
    "model,video,limit",
    [
        ("local", None, 3),
        ("cloud", None, 1),
        ("local", {"provider_id": "b" * 32, "variants": 1}, 1),
    ],
)
def test_workers_atomically_limit_owner_across_batches(
    queue, monkeypatch, model, video, limit
):
    ids = [seed(queue, 1, model=model, video=video)[1][0] for _ in range(6)]
    gate = Event()
    finished = Queue()

    def blocked_render(*args):
        assert gate.wait(12)

    monkeypatch.setattr(production, "generate", blocked_render)
    # Multiple broker deliveries can arrive simultaneously, including a duplicate.
    with ThreadPoolExecutor(max_workers=8) as pool:
        jobs = [
            pool.submit(production.execute_unit, queue.store, queue.cloud, uid)
            for uid in [*ids, ids[0]]
        ]
        try:
            for job in jobs:
                job.add_done_callback(finished.put)
            for _ in range(len(jobs) - limit):
                finished.get(timeout=3).result()
            assert len(running(queue)) == limit
        finally:
            gate.set()
        for job in jobs:
            job.result()
    with queue.store.session() as db:
        assert (
            len(list(db.scalars(select(Unit.id).filter_by(status="succeeded"))))
            == limit
        )


def test_scheduler_bypasses_busy_owners_and_busy_paid_slots(queue):
    _, busy = seed(queue, 3)
    _, paid = seed(queue, 1, model="cloud", owner="other")
    seed(queue, 150)
    seed(queue, 1, owner="other", video={"provider_id": "b" * 32, "variants": 1})
    _, local = seed(queue, 1, owner="other")
    with queue.store.session.begin() as db:
        for uid in [*busy, *paid]:
            u = db.get(Unit, uid)
            u.status, u.fence = "running", new_id()
            u.available_at = utcnow() + timedelta(minutes=1)
    assert queue.next_id() == local[0]


def test_redis_reserves_only_capacity_and_rotates_owners(queue):
    queue.remote = True
    _, a = seed(queue, 5, owner="a")
    _, b = seed(queue, 2, owner="b", model="cloud")
    assert queue.next_id() == a[0]
    assert queue.next_id() == b[0]
    assert [queue.next_id(), queue.next_id()] == a[1:3]
    assert queue.next_id() is None
    with queue.store.session.begin() as db:
        db.get(Unit, b[0]).available_at = utcnow() - timedelta(seconds=1)
    assert queue.next_id() in b


def test_expired_video_stops_remaining_paid_requests(queue):
    bid, ids = seed(queue, 2, video={"provider_id": "b" * 32, "variants": 1})
    with queue.store.session.begin() as db:
        first = db.get(Unit, ids[0])
        first.status, first.fence = "running", new_id()
        first.available_at = utcnow() - timedelta(seconds=1)
    assert queue.next_id() is None
    with queue.store.session() as db:
        assert db.get(Unit, ids[0]).status == "failed"
        assert db.get(Unit, ids[1]).status == "queued"
        assert db.get(Batch, bid).status == "paused"


def test_video_only_uses_the_video_adapter_without_an_image_call(queue, monkeypatch):
    video = {"provider_id": "b" * 32, "variants": 2}
    bid, (uid,) = seed(queue, 1, model="cloud", video=video, copies=2)

    def encode(store, unit, config, profile, variant, path, key):
        with store.session() as db:
            assert db.get(Unit, uid).available_at > utcnow() + timedelta(minutes=45)
        path.write_bytes(key.encode())

    monkeypatch.setattr("app.batch_video.encode_ai", encode)
    production.execute_unit(queue.store, queue.cloud, uid)
    with queue.store.session() as db:
        assert db.get(Batch, bid).status == "succeeded"
        assert not db.get(Unit, uid).item.get("cover_asset_id")
        assert {
            queue.store.existing(d.id).read_text() for d in db.scalars(select(Delivery))
        } == {
            f"{uid}-tt_video-video-1",
            f"{uid}-tt_video-video-2",
        }


def test_paid_slot_opt_in_allows_two_in_one_batch(web_queue, api):
    queue = web_queue
    assert api.put(API + "/dispatch", json={"cloud_limit": 2}).is_success
    _, ids = seed(queue, 3, model="cloud")
    with queue.store.session.begin() as db:
        u = db.get(Unit, ids[0])
        u.status, u.fence = "running", new_id()
        u.available_at = utcnow() + timedelta(minutes=5)
    assert queue.next_id() == ids[1]
    queue.remote = True
    assert queue.next_id() == ids[1]
    assert queue.next_id() is None


def test_local_movies_share_two_encoder_slots(queue, monkeypatch):
    _, ids = seed(queue, 3, video={"variants": 1})
    ready, release = Queue(), Event()

    def movie(path, *args):
        ready.put(path)
        assert release.wait(10)
        path.write_bytes(b"mp4")

    monkeypatch.setattr(production, "movie", movie)
    with ThreadPoolExecutor(max_workers=3) as pool:
        jobs = [
            pool.submit(production.execute_unit, queue.store, queue.cloud, uid)
            for uid in ids
        ]
        try:
            for _ in range(2):
                ready.get(timeout=3)
            with pytest.raises(Empty):
                ready.get(timeout=0.5)
            assert running(queue) == set(ids)
        finally:
            release.set()
        for job in jobs:
            job.result()
    with queue.store.session() as db:
        assert len(list(db.scalars(select(Delivery)))) == 3


@pytest.mark.parametrize("action", ["pause", "cancel"])
def test_control_stops_before_next_file_and_preserves_deliveries(
    web_queue, monkeypatch, api, action
):
    queue = web_queue
    bid, (uid,) = seed(queue, 1, copies=2)
    path = API + "/batches/" + bid
    attempts = []

    def render(cfg, photos, canvas):
        attempts.append(canvas.variant)
        if len(attempts) == 1:
            assert api.post(path + "/" + action).is_success
        return Image.new("RGB", canvas.size)

    monkeypatch.setattr(production, "compose", render)
    production.execute_unit(queue.store, queue.cloud, uid)
    assert attempts == [0]
    assert api.get(path).json()["completed"] == 1
    if action == "pause":
        assert api.get(path).json()["status"] == "paused"
        assert api.post(path + "/resume").is_success
        assert queue.next_id() == uid
        production.execute_unit(queue.store, queue.cloud, uid)
        assert attempts == [0, 1]
        assert api.get(path).json()["status"] == "succeeded"
    else:
        assert api.get(path).json()["status"] == "cancelled"
        assert queue.next_id() is None
    with queue.store.session() as db:
        assert len(list(db.scalars(select(Delivery)))) == len(attempts)


def test_pending_admission_can_resume_without_replaying_a_request(
    web_queue, api, monkeypatch
):
    q = web_queue
    bid, (uid,) = seed(q, 1, model="cloud")
    path = API + "/batches/" + bid

    # A different request holds the shared cloud slot until the batch pauses.
    def slot_held(client):
        production.execute_unit(q.store, q.cloud, uid)

    def pause(seconds):
        api.post(path + "/pause").raise_for_status()

    monkeypatch.setattr(
        dispatch, "time", SimpleNamespace(monotonic=time.monotonic, sleep=pause)
    )
    job = SimpleNamespace(owner="local")
    dispatch.invoke(q.store, job, "image", None, new_id(), None, slot_held)
    assert api.get(path).json()["status"] == "paused"
    assert api.get(path + "/items").json()["items"][0]["status"] == "queued"
    assert api.get(API + "/dispatch").json()["metrics"]["calls"] == 1
    api.post(path + "/resume").raise_for_status()
    assert q.next_id() == uid


def test_auto_pause_withdraws_unstarted_redis_reservations(web_queue, api, monkeypatch):
    q = web_queue
    q.remote = True
    api.put(API + "/dispatch", json={"cloud_limit": 2}).raise_for_status()
    bid, ids = seed(q, 2, model="cloud")
    assert [q.next_id(), q.next_id()] == ids

    def failure(*args):
        raise production.ProviderError("拒绝")

    monkeypatch.setattr(production, "generate", failure)
    production.execute_unit(q.store, q.cloud, ids[0])
    path = API + "/batches/" + bid
    assert api.get(path).json()["status"] == "paused"
    api.post(path + "/resume").raise_for_status()
    assert q.next_id() == ids[1]


def test_late_broker_message_cannot_bypass_a_paid_lease_expiry(
    web_queue, api, monkeypatch
):
    q = web_queue
    api.put(API + "/dispatch", json={"cloud_limit": 2}).raise_for_status()
    bid, ids = seed(q, 2, model="cloud")
    with q.store.session.begin() as db:
        first = db.get(Unit, ids[0])
        first.status, first.fence = "running", new_id()
        first.available_at = utcnow() - timedelta(seconds=1)
    monkeypatch.setattr(
        production, "generate", lambda *args: pytest.fail("sent after expiry")
    )
    production.execute_unit(q.store, q.cloud, ids[1])
    with q.store.session() as db:
        assert db.get(Unit, ids[1]).status == "queued"
        assert db.get(Batch, bid).status == "paused"


def test_late_local_writer_cannot_overwrite_new_claim(queue):
    bid, (uid,) = seed(queue, 1)
    original = production.claim(queue.store, uid)
    with queue.store.session.begin() as db:
        db.get(Unit, uid).available_at = utcnow() - timedelta(seconds=1)
    assert queue.next_id() == uid
    current = production.claim(queue.store, uid)
    production.run_claimed(queue.store, queue.cloud, *original)
    assert running(queue) == {uid}
    production.run_claimed(queue.store, queue.cloud, *current)
    with queue.store.session() as db:
        assert db.get(Batch, bid).status == "succeeded"
        fid = db.scalars(select(Delivery.id)).one()
        with Image.open(queue.store.existing(fid)) as image:
            assert image.size == (1080, 1080)


def claim_in_process(uid):
    store = Store()
    try:
        return bool(production.claim(store, uid))
    finally:
        store.engine.dispose()


def test_processes_share_the_same_paid_cap(queue):
    ids = [seed(queue, 1, model="cloud")[1][0] for _ in range(5)]
    with ProcessPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(claim_in_process, ids)) == 1
    assert len(running(queue)) == 1


def test_concurrent_duplicate_keeps_original_batch_after_quote_change(
    web_queue, api, app, monkeypatch
):
    data = sample_plan(api)
    cloud_setup(api, app, data, [])
    body = prepare(api, data)
    url = API + "/batches"
    arrived, release = Event(), Event()
    validate = dispatch.validate_quote

    def delayed_validation(db, owner, snap):
        if not arrived.is_set():
            arrived.set()
            assert release.wait(15)
        validate(db, owner, snap)

    monkeypatch.setattr(dispatch, "validate_quote", delayed_validation)
    with ThreadPoolExecutor(max_workers=1) as pool:
        early = pool.submit(api.post, url, headers=HEADER, json=body)
        try:
            assert arrived.wait(5)
            launched = api.post(url, headers=HEADER, json=body)
            launched.raise_for_status()
            api.put(API + "/dispatch", json={"workers": 4}).raise_for_status()
        finally:
            release.set()
        duplicate = early.result()
    assert duplicate.status_code == 202
    assert duplicate.json()["id"] == launched.json()["id"]
    assert duplicate.json()["quote"]["revision"] == 0
    assert api.get(url).json()["total"] == 1
