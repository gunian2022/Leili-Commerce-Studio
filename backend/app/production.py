"""Durable SKU / locale workers. Provider calls never run inside database transactions."""

import logging
import os
import subprocess
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import BoundedSemaphore, Event, Thread

from fastapi import HTTPException
from sqlalchemy import select, update

from .assets import ordered_paths
from .batches import Batch, Delivery, Unit, slug, withdraw_reservations
from .cloud import ProviderError
from .movie import movie
from .plans import product_description
from .render import Canvas, LayoutError, compose
from .schemas import Create
from .storage import Asset, new_id, utcnow

log = logging.getLogger(__name__)
ACTIVE = ("running", "queued")
LEASE = timedelta(minutes=5)
# Four possible 600s video attempts, admission waits, verification and encoding.
PAID_LEASE = timedelta(hours=1)
ENCODERS = BoundedSemaphore(2)
LANG = {"en": "英语", "ja": "日语", "zh": "简体中文"}
RATIO = {"tt_photo": "9:16", "ig_carousel": "4:5", "fb_feed": "1:1"}


def paid(config):
    return config["production"]["model"] == "cloud" or bool(
        (config.get("video") or {}).get("provider_id")
    )


def lock_batch(db, bid):
    # Always lock Batch before Unit, matching cancel. Works on SQLite and PostgreSQL.
    db.execute(update(Batch).where(Batch.id == bid).values(status=Batch.status))
    return db.get(Batch, bid, populate_existing=True)


def finish(db, bid, cloud_failure=False):
    unit = select(Unit.id).where(Unit.batch_id == bid).limit(1)
    if db.scalar(unit.where(Unit.status.in_(ACTIVE))):
        if cloud_failure:
            db.execute(
                update(Batch)
                .where(Batch.id == bid, Batch.status.in_(ACTIVE))
                .values(status="paused")
            )
            withdraw_reservations(db, bid)
        return
    status = "succeeded"
    if db.scalar(unit.where(Unit.status == "failed")):
        status = (
            "partial"
            if db.scalar(select(Delivery.id).filter_by(batch_id=bid).limit(1))
            else "failed"
        )
    db.execute(
        update(Batch)
        .where(Batch.id == bid, Batch.status != "cancelled")
        .values(status=status)
    )


def work_config(unit, config, profile):
    item = unit.item
    prod = config["production"]
    brand = dict(prod["brand"])
    lang = item["locale"].split("-")[0]
    brand.update(
        platform=profile["platform"],
        country=item["market"],
        language=LANG.get(lang, item["locale"]),
    )
    description = product_description(
        item["name"], item["product_version"], item["facts"]
    )
    return Create.model_validate(
        {
            "model": prod["model"],
            "provider_id": prod["provider_id"],
            "dimensions": item["dimensions"],
            "description": description,
            "brand": brand,
            "asset_ids": item["ordered_assets"],
            "settings": {
                "counts": config["image_counts"] or {"scene": 1},
                "quality": "2K",
                "ratio": RATIO.get(profile["id"], "9:16"),
                "layouts": {},
                "aplus": {"mode": "new", "types": [], "modules": [], "counts": {}},
            },
        }
    )


class StopWork(Exception):
    pass


class PauseWork(Exception):
    pass


def protect(db, unit, fence, lease):
    changed = db.execute(
        update(Unit)
        .where(Unit.id == unit.id, Unit.status == "running", Unit.fence == fence)
        .values(available_at=utcnow() + lease)
    )
    if not changed.rowcount:
        raise StopWork


def generate(store, cloud, unit, config, fence):
    item = unit.item
    prod = config["production"]
    is_cloud = prod["model"] == "cloud"
    ai_video = (config["video"] or {}).get("provider_id")
    lease = PAID_LEASE if paid(config) else LEASE
    with store.session() as db:
        photos = ordered_paths(db, store, unit.owner, item["ordered_assets"])
        done = {
            d.slot: d.id
            for d in db.scalars(select(Delivery).filter_by(unit_id=unit.id))
        }
        if prod["provider_id"] and (config["images"] or not ai_video):
            from .providers import resolve_provider

            cloud = resolve_provider(db, store, unit.owner, prod["provider_id"])

    def checkpoint():
        with store.session.begin() as db:
            state = db.scalar(
                select(Batch.status).filter_by(id=unit.batch_id).with_for_update()
            )
            if state == "paused":
                raise PauseWork
            if state not in ACTIVE:
                raise StopWork
            protect(db, unit, fence, lease)

    def output(profile, kind, n, write):
        slot = f"{profile['id']}-{kind}-{n + 1}"
        if slot in done:
            return store.existing(done[slot])
        checkpoint()
        fid = new_id()
        path = store.path(fid)
        info = {
            "position": unit.position,
            "sku": item["product_version"],
            "name": item["name"],
            "market": item["market"],
            "locale": item["locale"],
            "profile": profile["id"],
            "kind": profile["kind"],
            "type": kind,
            "index": n + 1,
            "width": profile["width"],
            "height": profile["height"],
            "duration_sec": profile.get("duration_sec"),
            "filename": f"{slug(item['product_version'])}-{slot}.{profile['extension']}",
        }
        try:
            write(path, f"{unit.id}-{slot}")
            with store.session.begin() as db:
                protect(db, unit, fence, lease)
                db.add(
                    Delivery(
                        id=fid,
                        owner=unit.owner,
                        unit_id=unit.id,
                        batch_id=unit.batch_id,
                        slot=slot,
                        info=info,
                    )
                )
        except Exception:
            path.unlink(missing_ok=True)
            raise
        return path

    def still(path, key):
        if is_cloud:
            from .dispatch import invoke

            picture = invoke(
                store,
                unit,
                "image",
                prod["provider_id"],
                key,
                cloud,
                lambda client: client.edit(cfg, photos, canvas, key),
            )
        else:
            picture = compose(cfg, photos, canvas)
        with picture:
            if picture.size != canvas.size:
                raise ValueError("模型返回的画布尺寸不匹配")
            for quality in (92, 84, 75):
                picture.convert("RGB").save(
                    path, "JPEG", quality=quality, optimize=True
                )
                if path.stat().st_size < 8_000_000:
                    return
            raise ValueError("图片超过大小限制")

    art = {}
    for profile in config["profiles"]:
        if profile["kind"] != "image":
            continue
        cfg = work_config(unit, config, profile)
        for kind, count in config["image_counts"].items():
            for n in range(count):
                canvas = Canvas(kind, (profile["width"], profile["height"]), n)
                art.setdefault(profile["platform"], []).append(
                    output(profile, kind, n, still)
                )

    if config["video"]:
        videos = [p for p in config["profiles"] if p["kind"] == "video"]
        if is_cloud and not art and not ai_video:
            checkpoint()
            cfg = work_config(unit, config, videos[0])
            canvas = Canvas("scene", (1080, 1920))
            fid = item.get("cover_asset_id")
            if fid:
                visual = store.existing(fid)
            else:
                fid = new_id()
                visual = store.path(fid)
                try:
                    still(visual, f"{unit.id}-video-cover")
                    with store.session.begin() as db:
                        protect(db, unit, fence, lease)
                        db.get(Unit, unit.id).item = {**item, "cover_asset_id": fid}
                        db.add(
                            Asset(
                                owner=unit.owner,
                                id=fid,
                                mime="image/jpeg",
                                width=1080,
                                height=1920,
                                name=f"{slug(item['product_version'])}-{item['market']}-{item['locale']}-主视觉-{unit.id[:8]}.jpg",
                            )
                        )
                except Exception:
                    visual.unlink(missing_ok=True)
                    raise
            art["shared"] = [visual]
        for profile in videos:
            cfg = work_config(unit, config, profile)
            for variant in range(config["video"]["variants"]):

                def encode(path, key, cfg=cfg, profile=profile, variant=variant):
                    if ai_video:
                        from .batch_video import encode_ai

                        return encode_ai(
                            store, unit, config, profile, variant, path, key
                        )
                    while not ENCODERS.acquire(timeout=30):
                        checkpoint()
                    try:
                        checkpoint()
                        visuals = art.get(profile["platform"]) or next(
                            iter(art.values()), []
                        )
                        movie(
                            path,
                            cfg,
                            [*visuals, *photos],
                            profile,
                            variant,
                            item["name"] or item["product_version"],
                            item["facts"],
                            prod["music"],
                        )
                    finally:
                        ENCODERS.release()

                output(profile, "video", variant, encode)


def workload(db, *, owner=None, reservations=False):
    """Only running units and unexpired broker reservations consume capacity."""
    busy = Unit.status == "running"
    if reservations:
        busy |= (
            (Unit.status == "queued")
            & Unit.fence.is_not(None)
            & (Unit.available_at > utcnow())
        )
    query = (
        select(Unit.owner, Batch.config)
        .join(Batch, Batch.id == Unit.batch_id)
        .where(busy)
    )
    if owner is not None:
        query = query.where(Unit.owner == owner)
    total, cloud = Counter(), Counter()
    for account, config in db.execute(query):
        total[account] += 1
        if paid(config):
            cloud[account] += 1
    return total, cloud


def reclaim_expired(db, batch, now):
    """Recover expired units under the batch lock, invalidating stale writers."""
    chargeable = paid(batch.config)
    state = "failed" if chargeable else "queued"
    if batch.status == "cancelled":
        state = "cancelled"
    error = "云端任务已中断，请核对用量" if chargeable else None
    changed = db.execute(
        update(Unit)
        .where(
            Unit.batch_id == batch.id,
            Unit.status == "running",
            Unit.available_at <= now,
        )
        .values(status=state, fence=None, error=error, available_at=now)
    )
    if changed.rowcount:
        finish(db, batch.id, chargeable)
    return changed.rowcount


def claim(store, uid, *, reserve=False):
    """Serialize admission across batches, API processes and broker workers."""
    from .dispatch import limits, lock_owner

    with store.session.begin() as db:
        row = db.execute(
            select(Unit.owner, Unit.batch_id).filter_by(id=uid, status="queued")
        ).first()
        if not row:
            return
        owner, bid = row
        lock_owner(db, owner)
        batch = lock_batch(db, bid)
        if not batch or batch.status not in ACTIVE:
            return
        config = batch.config
        # A delayed Redis message may arrive before the scheduler's sweep.
        if paid(config) and reclaim_expired(db, batch, utcnow()):
            return
        workers, paid_limit = limits(db, owner)
        total, cloud = workload(db, owner=owner, reservations=reserve)
        if total[owner] >= workers or (paid(config) and cloud[owner] >= paid_limit):
            return
        now = utcnow()
        ready = update(Unit).where(Unit.id == uid, Unit.status == "queued")
        if reserve:
            # The broker only transports the ID. Expired reservations are
            # eligible again if a message is lost before the worker starts.
            return db.execute(
                ready.where(Unit.available_at <= now).values(
                    fence=new_id(), available_at=now + timedelta(seconds=30)
                )
            ).rowcount
        lease = PAID_LEASE if paid(config) else LEASE
        changed = db.execute(
            ready.values(status="running", fence=new_id(), available_at=now + lease)
        )
        if not changed.rowcount:
            return
        batch.status = "running"
        return db.get(Unit, uid), config


def execute_unit(store, cloud, uid):
    claimed = claim(store, uid)
    if claimed:
        run_claimed(store, cloud, *claimed)


def run_claimed(store, cloud, unit, config):
    from .dispatch import AdmissionStopped

    uid, fence = unit.id, unit.fence
    state, error = "succeeded", None
    try:
        generate(store, cloud, unit, config, fence)
    except (PauseWork, AdmissionStopped):
        state = "queued"
    except StopWork:
        state = "cancelled"
    except Exception as exc:  # noqa: BLE001 - isolate and sanitize a single failed unit
        state = "failed"
        log.error("商品任务 %s 失败，错误类型 %s", uid, type(exc).__name__)
        error = "生成未完成，请检查图片、磁盘和模型配置"
        if isinstance(exc, (ProviderError, LayoutError)):
            error = str(exc)
        elif isinstance(exc, HTTPException):
            error = "关联的图片或模型不可用，请重新检查"
        elif isinstance(exc, (subprocess.SubprocessError, FileNotFoundError)):
            error = "编码失败，请检查 FFmpeg、素材文件和磁盘空间"
        if paid(config):
            error += "。请核对服务商用量，系统不会自动重新执行此商品"
    with store.session.begin() as db:
        batch = lock_batch(db, unit.batch_id)
        if state == "queued" and batch.status == "cancelled":
            state = "cancelled"
        changed = db.execute(
            update(Unit)
            .where(Unit.id == uid, Unit.fence == fence, Unit.status == "running")
            .values(status=state, fence=None, error=error, available_at=utcnow())
        )
        if changed.rowcount:
            finish(db, unit.batch_id, state == "failed" and paid(config))


class ProductionQueue:
    def __init__(self, store, cloud):
        self.store = store
        self.cloud = cloud
        self.wake, self.stop = Event(), Event()
        self.thread = Thread(target=self.run, name="studio-batch", daemon=True)
        self.remote = bool(os.getenv("MEDIA_REDIS_URL"))
        self.last_owner = ""

    def close(self):
        self.stop.set()
        self.wake.set()
        self.thread.join()

    def reclaim(self, db, now):
        expired = (Unit.status == "running", Unit.available_at <= now)
        bid = db.scalar(
            select(Unit.batch_id).where(*expired).order_by(Unit.available_at).limit(1)
        )
        if bid:
            reclaim_expired(db, lock_batch(db, bid), now)

    def candidate(self, db, now):
        from .dispatch import limits

        ready = (
            select(Unit.id)
            .where(
                Unit.batch_id == Batch.id,
                Unit.status == "queued",
                Unit.available_at <= now,
            )
            .order_by(Unit.available_at, Unit.position)
            .limit(1)
            .scalar_subquery()
        )
        # Visit owners in a ring. A large or throttled batch must not hide an
        # eligible unit, even if it occupies thousands of earlier queue rows.
        query = (
            select(Batch.owner, Batch.config, ready)
            .where(Batch.status.in_(ACTIVE))
            .order_by(
                Batch.owner <= self.last_owner,
                Batch.owner,
                Batch.created_at,
                Batch.id,
            )
        )
        total, cloud = workload(db, reservations=True)
        previous = None
        for owner, config, uid in db.execute(query):
            if not uid:
                continue
            if owner != previous:
                workers, paid_limit = limits(db, owner)
                previous = owner
            if total[owner] < workers and (
                not paid(config) or cloud[owner] < paid_limit
            ):
                self.last_owner = owner
                return uid

    def next_id(self):
        with self.store.session.begin() as db:
            now = utcnow()
            self.reclaim(db, now)
            uid = self.candidate(db, now)
        if self.remote and uid and not claim(self.store, uid, reserve=True):
            return None
        return uid

    def completed(self, future):
        error = future.exception()
        if error:
            log.error("生产线程退出，等待租约恢复 %s", type(error).__name__)
        self.wake.set()

    def run(self):
        from .dispatch import worker_cap

        cap = worker_cap()
        pending = set()
        with ThreadPoolExecutor(
            max_workers=cap, thread_name_prefix="studio-unit"
        ) as pool:
            while not self.stop.is_set():
                self.wake.clear()
                pending = {job for job in pending if not job.done()}
                try:
                    if len(pending) < cap and (uid := self.next_id()):
                        if self.remote:
                            from .worker import produce

                            produce.apply_async(args=[uid], retry=False)
                            self.stop.wait(0.08)
                        else:
                            # Claim before submitting, so the next pass sees the
                            # occupied slot without an unbounded executor backlog.
                            claimed = claim(self.store, uid)
                            if claimed:
                                job = pool.submit(
                                    run_claimed, self.store, self.cloud, *claimed
                                )
                                pending.add(job)
                                job.add_done_callback(self.completed)
                        continue
                except Exception as exc:  # noqa: BLE001 - transient database/broker outage
                    log.error("生产调度等待重试 %s", type(exc).__name__)
                self.wake.wait(1)
