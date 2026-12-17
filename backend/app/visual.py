"""Owner-scoped, durable still-image jobs. Each provider result is committed once."""

import logging
import re
from datetime import UTC, date, datetime, time, timedelta
from threading import Event, Thread
from typing import Annotated, Literal
from uuid import NAMESPACE_URL, uuid5
from zipfile import ZipFile

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from PIL import Image
from pydantic import BaseModel, Field
from sqlalchemy import JSON, ForeignKey, Index, UniqueConstraint, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column, relationship, selectinload

from .assets import MAX_BYTES, ordered_paths
from .auth import Owner
from .cloud import Cloud, ProviderError
from .creations import KEY
from .dispatch import check_revision, invoke
from .providers import resolve_provider
from .queueing import CLOUD_UNKNOWN, LEASE
from .render import LayoutError
from .schemas import AssetView, Body, FileID, FileView, Page, binary_response
from .storage import (
    API,
    Asset,
    Base,
    Database,
    Job,
    Owned,
    Storage,
    Store,
    new_id,
    owned,
    utcnow,
)
from .visual_config import CONFIG, VisualConfig, targets

router = APIRouter(prefix="/visual")
log = logging.getLogger(__name__)


class VisualJob(Owned):
    __tablename__ = "media_visual_jobs"
    __table_args__ = (
        UniqueConstraint("owner", "key"),
        Index("ix_visual_ready", "status", "available_at"),
    )
    key: Mapped[str]
    config: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(default="queued")
    total: Mapped[int]
    error: Mapped[str | None]
    fence: Mapped[str | None]
    available_at: Mapped[datetime] = mapped_column(default=utcnow)
    outputs: Mapped[list["VisualImage"]] = relationship(order_by="VisualImage.position")

    def public(self):
        return {
            "id": self.id,
            "tool": self.config["tool"],
            "status": self.status,
            "total": self.total,
            "completed": len(self.outputs),
            "error": self.error,
            "created_at": self.created_at.replace(tzinfo=UTC),
            "config": self.config,
            "outputs": [row.public() for row in self.outputs],
        }


class VisualImage(Base):
    __tablename__ = "media_visual_images"
    __table_args__ = (UniqueConstraint("job_id", "position"),)
    id: Mapped[str] = mapped_column(primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey(VisualJob.id))
    position: Mapped[int]
    name: Mapped[str]
    width: Mapped[int]
    height: Mapped[int]

    def public(self):
        return {
            "id": self.id,
            "name": self.name,
            "width": self.width,
            "height": self.height,
            "url": f"{API}/visual/{self.job_id}/images/{self.id}",
        }


class ImageView(FileView):
    name: str


class VisualView(BaseModel):
    id: str
    tool: str
    status: Literal["queued", "running", "succeeded", "failed"]
    total: int
    completed: int
    created_at: datetime
    config: dict
    error: str | None
    outputs: list[ImageView]


class SaveResults(Body):
    source: Literal["studio", "visual"]
    job_id: FileID
    ids: list[FileID] = Field(min_length=1, max_length=50)


def saved_asset(store, owner, out, name):
    # An immutable PNG may have two metadata references. Removing an asset only
    # hides that reference, so existing downloads and video jobs stay valid.
    original = store.existing(out.id)
    if original.stat().st_size <= MAX_BYTES:
        return Asset(
            id=out.id,
            owner=owner,
            name=name,
            mime="image/png",
            width=out.width,
            height=out.height,
        )
    # Oversized results get a separate, bounded JPEG for the resource pool.
    asset_id = uuid5(NAMESPACE_URL, "leili:preview:v1:" + out.id).hex
    derived = store.path(asset_id)
    if not derived.exists():
        temp = store.path(new_id())
        try:
            with Image.open(original) as image:
                image.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
                canvas = Image.new("RGB", image.size, "white")
                canvas.paste(
                    image,
                    mask=image.getchannel("A") if "A" in image.getbands() else None,
                )
                canvas.save(temp, "JPEG", quality=91)
            if temp.stat().st_size > MAX_BYTES:
                raise HTTPException(413, "缩放后仍超过资源池限制")
            try:
                derived.hardlink_to(temp)
            except FileExistsError:
                pass
        finally:
            temp.unlink(missing_ok=True)
    with Image.open(store.existing(asset_id)) as preview:
        return Asset(
            id=asset_id,
            owner=owner,
            name=name[:-4] + "-预览.jpg",
            mime="image/jpeg",
            width=preview.width,
            height=preview.height,
        )


@router.post("/save-assets", response_model=list[AssetView])
def save_assets(body: SaveResults, owner: Owner, db: Database, store: Storage):
    if len(set(body.ids)) != len(body.ids):
        raise HTTPException(422, "请勿重复选择成品")
    job = owned(db, Job if body.source == "studio" else VisualJob, owner, body.job_id)
    rows = {out.id: out for out in job.outputs}
    if not rows.keys() >= set(body.ids):
        raise HTTPException(404, "成品不属于所选任务")
    copies = []
    for key in body.ids:
        out = rows[key]
        name = (
            out.name
            if body.source == "visual"
            else f"电商套图-{job.id[:6]}-{out.position + 1:02}.png"
        )
        copies.append(saved_asset(store, owner, out, name))
    # Repeated saves restore a hidden asset and preserve the chosen order.
    for attempt in range(2):
        result = []
        with db.no_autoflush:
            for item in copies:
                current = db.get(Asset, item.id)
                if current:
                    if current.owner != owner:
                        raise HTTPException(404, "找不到对应成品")
                    current.deleted = False
                else:
                    db.add(item)
                result.append(current or item)
        try:
            db.commit()
            return [item.public() for item in result]
        except IntegrityError:
            db.rollback()
            if attempt:
                raise HTTPException(409, "资源池正在更新，请稍后重试") from None


@router.post("", response_model=VisualView)
def submit(
    body: VisualConfig,
    key: KEY,
    request: Request,
    owner: Owner,
    db: Database,
    store: Storage,
):
    config = body.model_dump()
    lookup = select(VisualJob).filter_by(owner=owner, key=key)

    def replay(row):
        if row.config != config:
            raise HTTPException(409, "幂等键已用于不同的生成参数")
        return row.public()

    existing = db.scalar(lookup)
    if existing:
        return replay(existing)
    if body.model == "cloud":
        check_revision(db, owner, request)
    ordered_paths(db, store, owner, body.assets + body.references)
    if body.provider_id:
        resolve_provider(db, store, owner, body.provider_id)
    elif body.model == "cloud" and not request.app.state.cloud.images:
        raise HTTPException(503, "请先配置云端图片模型")
    job = VisualJob(
        owner=owner,
        key=key,
        config=config,
        total=sum(1 for _ in targets(body)),
        outputs=[],
    )
    db.add(job)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(lookup)
        if not existing:
            raise
        return replay(existing)
    request.app.state.visual.wake.set()
    return job.public()


@router.get("", response_model=Page[VisualView])
def history(
    owner: Owner,
    db: Database,
    q: str = Query("", max_length=200),
    tool: str = Query("", max_length=64),
    start: date | None = None,
    end: date | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
):
    query = db.query(VisualJob).filter_by(owner=owner)
    if start and end and start > end:
        raise HTTPException(422, "开始日期不能晚于结束日期")
    if start and start > date.min:
        query = query.filter(
            VisualJob.created_at
            >= datetime.combine(start, time.min) - timedelta(hours=8)
        )
    if end:
        query = query.filter(
            VisualJob.created_at < datetime.combine(end, time(hour=16))
        )
    if tool:
        query = query.filter(VisualJob.config["tool"].as_string() == tool)
    if q.strip():
        query = query.filter(
            or_(
                *(
                    VisualJob.config[k]
                    .as_string()
                    .icontains(q.strip(), autoescape=True)
                    for k in ("description", "prompt")
                )
            )
        )
    rows = query.options(selectinload(VisualJob.outputs)).order_by(
        VisualJob.created_at.desc(), VisualJob.id
    )
    return {
        "total": query.count(),
        "items": [row.public() for row in rows.offset(offset).limit(limit)],
    }


@router.get("/{job_id}", response_model=VisualView)
def detail(job_id: str, owner: Owner, db: Database):
    return owned(db, VisualJob, owner, job_id).public()


@router.get(
    "/{job_id}/images/{image_id}",
    response_class=FileResponse,
    responses=binary_response("image/png"),
)
def download(job_id: str, image_id: str, owner: Owner, db: Database, store: Storage):
    owned(db, VisualJob, owner, job_id)
    row = db.scalar(select(VisualImage).filter_by(job_id=job_id, id=image_id))
    if not row:
        raise HTTPException(404, "图片不存在")
    return FileResponse(
        store.existing(row.id),
        media_type="image/png",
        filename=row.name,
        content_disposition_type="inline",
    )


class _ZipBuffer:
    """Non-seekable ZipFile output. Only one chunk and the final directory are buffered."""

    def __init__(self):
        self.data = bytearray()

    def write(self, data):
        self.data.extend(data)
        return len(data)

    def flush(self):
        pass

    def drain(self):
        chunk = bytes(self.data)
        self.data.clear()
        return chunk


def archive_chunks(files):
    buffer = _ZipBuffer()
    with ZipFile(buffer, "w") as zip_file:
        for path, name in files:
            with path.open("rb") as source, zip_file.open(name, "w") as dest:
                while data := source.read(256 * 1024):
                    dest.write(data)
                    yield buffer.drain()
    yield buffer.drain()


@router.get(
    "/export/archive",
    response_class=StreamingResponse,
    responses=binary_response("application/zip"),
)
def export(
    owner: Owner,
    db: Database,
    store: Storage,
    ids: Annotated[list[str], Query(min_length=1, max_length=20)],
):
    if len(set(ids)) != len(ids):
        raise HTTPException(422, "请勿重复选择任务")
    files = []
    for job_id in ids:
        job = owned(db, VisualJob, owner, job_id)
        if not job.outputs or job.status not in ("succeeded", "failed"):
            raise HTTPException(409, "请先等待所选任务产出成品")
        files.extend(
            (store.existing(item.id), f"{job.id}/{item.name}") for item in job.outputs
        )
    db.close()
    return StreamingResponse(
        archive_chunks(files),
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="visual-collection.zip"'},
    )


@router.get(
    "/{job_id}/archive",
    response_class=StreamingResponse,
    responses=binary_response("application/zip"),
)
def archive(job_id: str, owner: Owner, db: Database, store: Storage):
    job = owned(db, VisualJob, owner, job_id)
    files = [(store.existing(item.id), item.name) for item in job.outputs]
    if not files:
        raise HTTPException(409, "暂无可打包的成品")
    db.close()
    return StreamingResponse(
        archive_chunks(files),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="visual-{job.id}.zip"'},
    )


class VisualQueue:
    def __init__(self, store: Store, cloud: Cloud):
        self.store, self.cloud = store, cloud
        self.wake, self.stop = Event(), Event()
        self.thread = Thread(target=self._loop, name="visual-worker", daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        self.wake.set()
        self.thread.join()

    def _loop(self):
        while not self.stop.is_set():
            self.wake.clear()
            try:
                job = self._claim()
                if job:
                    self._render(job)
                    continue
            except Exception as exc:  # noqa: BLE001 - transient database failure
                log.error("图片调度异常，错误类别 %s", type(exc).__name__)
            self.wake.wait(1)

    def _claim(self):
        with self.store.session.begin() as db:
            job = db.scalar(
                select(VisualJob)
                .where(
                    VisualJob.status.in_(["queued", "running"]),
                    VisualJob.available_at <= utcnow(),
                )
                .order_by(VisualJob.available_at)
                .limit(1)
            )
            if not job:
                return None
            match = (
                update(VisualJob)
                .where(
                    VisualJob.id == job.id,
                    VisualJob.status == job.status,
                    VisualJob.available_at == job.available_at,
                    VisualJob.fence == job.fence,
                )
                .execution_options(synchronize_session=False)
            )
            if job.status == "running" and job.config.get("model") == "cloud":
                db.execute(
                    match.values(status="failed", fence=None, error=CLOUD_UNKNOWN)
                )
                return None
            fence = new_id()
            if not db.execute(
                match.values(
                    status="running", fence=fence, available_at=utcnow() + LEASE
                )
            ).rowcount:
                return None
            db.refresh(job)
            return job

    def _render(self, job):
        lease = update(VisualJob).where(
            VisualJob.id == job.id,
            VisualJob.status == "running",
            VisualJob.fence == job.fence,
        )
        cloud = self.cloud
        try:
            from .visual_render import render

            config = CONFIG.validate_python(job.config)
            with self.store.session() as db:
                files = ordered_paths(
                    db, self.store, job.owner, config.assets + config.references
                )
                done = set(
                    db.scalars(select(VisualImage.position).filter_by(job_id=job.id))
                )
                if config.provider_id:
                    cloud = resolve_provider(
                        db, self.store, job.owner, config.provider_id
                    )
            photos, refs = files[: len(config.assets)], files[len(config.assets) :]
            for pos, target in enumerate(targets(config)):
                if pos in done:
                    continue
                # Shutdown can yield safely between committed requests, never mid-request.
                with self.store.session.begin() as db:
                    if self.stop.is_set():
                        db.execute(
                            lease.values(
                                status="queued", fence=None, available_at=utcnow()
                            )
                        )
                        return
                    if not db.execute(
                        lease.values(available_at=utcnow() + LEASE)
                    ).rowcount:
                        return
                file_id = new_id()
                path = self.store.path(file_id)
                label = re.sub(r"[^\w +.-]", "_", target.label)
                pending = False
                try:
                    key = f"{job.id}-{pos}"

                    def paint(client, target=target, key=key):
                        return render(config, target, photos, refs, client, key)

                    with (
                        invoke(
                            self.store,
                            job,
                            "image",
                            config.provider_id,
                            key,
                            cloud,
                            paint,
                        )
                        if config.model == "cloud"
                        else paint(cloud)
                    ) as image:
                        item = VisualImage(
                            id=file_id,
                            job_id=job.id,
                            position=pos,
                            width=image.width,
                            height=image.height,
                            name=f"{pos + 1:04}-{label}.png",
                        )
                        with path.open("xb") as stream:
                            pending = True
                            image.save(stream, "PNG", compress_level=4)
                    with self.store.session.begin() as db:
                        final = pos + 1 == job.total
                        fields = (
                            {"status": "succeeded", "fence": None}
                            if final
                            else {"available_at": utcnow() + LEASE}
                        )
                        if not db.execute(lease.values(**fields)).rowcount:
                            return
                        db.add(item)
                    pending = False
                finally:
                    if pending:
                        path.unlink(missing_ok=True)
        except Exception as exc:  # noqa: BLE001 - isolate job failures from the worker
            log.error("图片任务 %s 失败，错误类别 %s", job.id, type(exc).__name__)
            if isinstance(exc, (LayoutError, ProviderError)):
                error = str(exc)
            elif job.config.get("model") == "cloud":
                error = CLOUD_UNKNOWN
            else:
                error = "图片处理失败，请检查素材、字体、图像依赖及可用磁盘空间"
            with self.store.session.begin() as db:
                db.execute(lease.values(status="failed", fence=None, error=error))
