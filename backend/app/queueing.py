"""The database is the durable queue. Redis only delivers job IDs."""

import logging
import os
from datetime import timedelta
from threading import Event, Thread

from sqlalchemy import select, update

from .assets import ordered_paths
from .cloud import Cloud, ProviderError
from .dispatch import invoke
from .render import LayoutError, canvases, compose
from .schemas import Create
from .storage import Job, Output, Store, new_id, utcnow

LOG = logging.getLogger(__name__)
LEASE = timedelta(minutes=10)
CLOUD_UNKNOWN = "云端任务中断，结果未知。请核对服务商记录后再操作，系统不会自动重发。"


def execute(store: Store, cloud: Cloud, job_id: str):
    fence = new_id()
    with store.session.begin() as db:
        claimed = db.execute(
            update(Job)
            .where(Job.id == job_id, Job.status == "queued")
            .values(status="running", fence=fence, available_at=utcnow() + LEASE)
        )
        if not claimed.rowcount:
            return
        job = db.get(Job, job_id)

    lease = update(Job).where(
        Job.id == job_id, Job.status == "running", Job.fence == fence
    )
    outputs, pending = [], []
    try:
        config = Create.model_validate(job.config)
        with store.session() as db:
            photos = ordered_paths(db, store, job.owner, config.asset_ids)
            if config.provider_id:
                from .providers import resolve_provider

                cloud = resolve_provider(db, store, job.owner, config.provider_id)
        for position, target in enumerate(canvases(config.settings)):
            # Do not hold a database transaction during a render or paid request.
            with store.session.begin() as db:
                if not db.execute(lease.values(available_at=utcnow() + LEASE)).rowcount:
                    return
            if config.model == "cloud":
                key = f"{job_id}-{position}"
                image = invoke(
                    store,
                    job,
                    "image",
                    config.provider_id,
                    key,
                    cloud,
                    lambda client, target=target, key=key: client.edit(
                        config, photos, target, key
                    ),
                )
            else:
                image = compose(config, photos, target)
            item = Output(
                id=new_id(),
                job_id=job_id,
                position=position,
                width=image.width,
                height=image.height,
                kind=target.kind,
                module=target.module,
            )
            path = store.path(item.id)
            with path.open("xb") as out:
                pending.append(path)
                image.save(out, format="PNG", compress_level=4)
            image.close()
            outputs.append(item)
            if config.model == "cloud":
                # Commit each paid result before attempting the next provider request.
                with store.session.begin() as db:
                    if not db.execute(
                        lease.values(available_at=utcnow() + LEASE)
                    ).rowcount:
                        return
                    db.add(item)
                pending.clear()
        if len(outputs) != job.total:
            raise ValueError("成品数量不符")
        with store.session.begin() as db:
            if not db.execute(lease.values(status="succeeded", fence=None)).rowcount:
                return
            if config.model == "local":
                db.add_all(outputs)
        pending.clear()
    except Exception as exc:  # noqa: BLE001 - the job boundary converts failures into user-visible states
        LOG.error("任务 %s 未完成，错误类别 %s", job_id, type(exc).__name__)
        error = "本地合成失败，请检查原始图片、字体及剩余磁盘空间"
        if job.config.get("model") == "cloud":
            error = str(exc) if isinstance(exc, ProviderError) else CLOUD_UNKNOWN
            if outputs:
                error += " 已保存的图片可单独下载。"
        elif isinstance(exc, LayoutError):
            error = str(exc)
        with store.session.begin() as db:
            db.execute(lease.values(status="failed", fence=None, error=error))
    finally:
        for path in pending:
            path.unlink(missing_ok=True)


class Queue:
    def __init__(self, store: Store, cloud: Cloud):
        self.store = store
        self.cloud = cloud
        self.wake, self.stop = Event(), Event()
        self.thread = Thread(target=self._loop, name="studio-dispatch", daemon=True)
        self.remote = bool(os.getenv("MEDIA_REDIS_URL"))

    def start(self):
        self.thread.start()

    def close(self):
        self.stop.set()
        self.wake.set()
        self.thread.join()

    def _next(self):
        with self.store.session.begin() as db:
            ready = select(Job).where(
                Job.status.in_(["queued", "running"]), Job.available_at <= utcnow()
            )
            row = db.scalar(ready.order_by(Job.available_at).limit(1))
            if row is None:
                return None
            conditional = update(Job).where(
                Job.id == row.id,
                Job.status == row.status,
                Job.available_at == row.available_at,
            )
            if row.status == "running":
                if row.config.get("model") == "cloud":
                    db.execute(
                        conditional.values(
                            status="failed", fence=None, error=CLOUD_UNKNOWN
                        )
                    )
                    return None
                db.execute(
                    conditional.values(
                        status="queued", fence=None, available_at=utcnow()
                    )
                )
                return None
            # Republish if the broker loses the message before a worker claims it.
            reschedule = conditional.values(
                available_at=utcnow() + timedelta(seconds=30)
            )
            if self.remote and not db.execute(reschedule).rowcount:
                return None
            return row.id

    def _loop(self):
        while not self.stop.is_set():
            self.wake.clear()
            try:
                job_id = self._next()
                if job_id:
                    if self.remote:
                        from .worker import render

                        render.apply_async(args=[job_id], retry=False)
                    else:
                        execute(self.store, self.cloud, job_id)
                    continue
            except Exception as exc:  # noqa: BLE001 - transient database/broker errors must not stop polling
                LOG.error("调度异常，将自动恢复，错误类别 %s", type(exc).__name__)
            self.wake.wait(1)
