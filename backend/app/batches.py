"""Revision 2 plans are immutable. A given plan can be launched at most once."""

import json
import re
import tempfile
from datetime import UTC, datetime
from typing import Literal
from zipfile import ZipFile

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import Field
from sqlalchemy import JSON, Index, UniqueConstraint, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column
from starlette.background import BackgroundTask

from .auth import Owner
from .creations import KEY, zip_stream
from .schemas import Body, FileID
from .storage import API, Database, Owned, Plan, Storage, new_id, owned, utcnow

router = APIRouter()


class Batch(Owned):
    __tablename__ = "media_batches"
    __table_args__ = (
        UniqueConstraint("owner", "key"),
        UniqueConstraint("owner", "plan_id"),
    )
    key: Mapped[str]
    plan_id: Mapped[str]
    config: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(default="queued")
    total: Mapped[int]
    targets: Mapped[int]
    sku_count: Mapped[int]


class Unit(Owned):
    __tablename__ = "media_batch_items"
    __table_args__ = (
        Index("media_work_ready", "status", "available_at"),
        Index("media_work_batch", "batch_id", "status"),
        Index("media_batch_ready", "batch_id", "status", "available_at", "position"),
        UniqueConstraint("batch_id", "position"),
    )
    batch_id: Mapped[str]
    position: Mapped[int]
    item: Mapped[dict] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(default="queued")
    error: Mapped[str | None]
    fence: Mapped[str | None]
    available_at: Mapped[datetime] = mapped_column(default=utcnow)


class Delivery(Owned):
    __tablename__ = "media_deliveries"
    __table_args__ = (
        UniqueConstraint("unit_id", "slot"),
        Index("media_files_batch", "batch_id", "created_at"),
    )
    batch_id: Mapped[str]
    unit_id: Mapped[str]
    slot: Mapped[str]
    info: Mapped[dict] = mapped_column(JSON)

    def public(self):
        return {"id": self.id, "url": f"{API}/deliveries/{self.id}/file", **self.info}


class BatchRequest(Body):
    plan_id: FileID
    hash: str = Field(pattern="^[0-9a-f]{64}$")
    confirm: bool = False
    confirmed_calls: int = Field(0, ge=0)
    # Accepted only for the preview-only v1 API.
    price_version: str | None = None
    budget_minor: int | None = None


def summaries(db, batches):
    ids = [b.id for b in batches]
    counts = dict(
        db.execute(
            select(Delivery.batch_id, func.count())
            .where(Delivery.batch_id.in_(ids))
            .group_by(Delivery.batch_id)
        ).all()
    )
    failures = dict(
        db.execute(
            select(Unit.batch_id, func.count())
            .where(Unit.batch_id.in_(ids), Unit.status == "failed")
            .group_by(Unit.batch_id)
        ).all()
    )
    return [
        {
            "id": b.id,
            "plan_id": b.plan_id,
            "title": b.config["production"]["title"],
            "model": b.config["production"]["model"],
            "status": b.status,
            "created_at": b.created_at.replace(tzinfo=UTC),
            "total": b.total,
            "targets": b.targets,
            "sku_count": b.sku_count,
            "profiles": [p["id"] for p in b.config["profiles"]],
            "completed": counts.get(b.id, 0),
            "failed": failures.get(b.id, 0),
            "images": b.config["images"],
            "videos": b.config["videos"],
            "cloud_calls": b.config["cloud_calls"],
            "quote": b.config.get("quote"),
        }
        for b in batches
    ]


def summary(db, batch):
    return summaries(db, [batch])[0]


@router.post("/batches", status_code=202)
def launch(
    body: BatchRequest,
    key: KEY,
    owner: Owner,
    db: Database,
    store: Storage,
    request: Request,
):
    plan = owned(db, Plan, owner, body.plan_id)
    if body.hash != plan.digest:
        raise HTTPException(409, "计划指纹不匹配，请重新预检")
    snap = plan.snapshot
    if snap.get("revision") != 2:
        raise HTTPException(501, "旧版预估无法执行，请在批量生产页重新创建")
    if snap["blocked"]:
        raise HTTPException(409, "计划包含未解决的错误")
    if body.price_version is not None or body.budget_minor is not None:
        raise HTTPException(422, "当前按模型调用次数确认，不支持金额预算字段")
    if not body.confirm or body.confirmed_calls != snap["cloud_calls"]:
        raise HTTPException(422, "请核对模型调用次数后确认")

    def previous():
        keyed = db.scalar(select(Batch).filter_by(owner=owner, key=key))
        if keyed is not None and keyed.plan_id != body.plan_id:
            raise HTTPException(409, "该提交键已关联其他计划")
        return keyed or db.scalar(
            select(Batch).filter_by(owner=owner, plan_id=body.plan_id)
        )

    existing = previous()
    if existing:
        return summary(db, existing)
    if snap["cloud_calls"]:
        from .dispatch import validate_quote

        try:
            validate_quote(db, owner, snap)
        except HTTPException:
            # Another submission may have launched this exact plan while we
            # waited for the account lock, before its budget or policy changed.
            existing = previous()
            if existing:
                return summary(db, existing)
            raise
    data = snap["input"]
    prod = data["production"]
    video_provider = (data["video"] or {}).get("provider_id")
    if video_provider:
        from .film_cloud import resolve

        resolve(db, store, owner, video_provider)
    needs_images = snap["images"] or not video_provider
    if needs_images and prod["provider_id"]:
        from .providers import resolve_provider

        resolve_provider(db, store, owner, prod["provider_id"])
    elif (
        needs_images and prod["model"] == "cloud" and not request.app.state.cloud.images
    ):
        raise HTTPException(503, "云端模型尚未配置")
    config = {k: snap[k] for k in ("profiles", "images", "videos", "cloud_calls")}
    config["quote"] = snap.get("quote")
    config.update({k: data[k] for k in ("production", "image_counts", "video")})
    items = data["items"]
    batch = Batch(
        id=new_id(),
        owner=owner,
        key=key,
        plan_id=plan.id,
        config=config,
        total=snap["images"] + snap["videos"],
        targets=sum(len(i["targets"]) for i in items),
        sku_count=len(items),
    )
    db.add(batch)
    try:
        db.flush()
        position = 0
        for item in items:
            product = {k: v for k, v in item.items() if k != "targets"}
            for target in item["targets"]:
                position += 1
                db.add(
                    Unit(
                        owner=owner,
                        batch_id=batch.id,
                        position=position,
                        item={**product, **target},
                    )
                )
                if position % 500 == 0:
                    db.flush()
        db.commit()
    except IntegrityError:
        db.rollback()
        recovered = previous()
        if not recovered:
            raise
        return summary(db, recovered)
    request.app.state.production.wake.set()
    return summary(db, batch)


@router.get("/batches")
def list_batches(
    owner: Owner,
    db: Database,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
):
    query = db.query(Batch).filter_by(owner=owner)
    data = (
        query.order_by(Batch.created_at.desc(), Batch.id)
        .offset(offset)
        .limit(limit)
        .all()
    )
    return {"items": summaries(db, data), "total": query.count()}


@router.get("/batches/{batch_id}")
def get_batch(batch_id: FileID, owner: Owner, db: Database):
    return summary(db, owned(db, Batch, owner, batch_id))


def withdraw_reservations(db, bid):
    # The batch is already locked. Late broker messages must still claim the
    # unit under the current batch state and owner limit.
    db.execute(
        update(Unit)
        .where(Unit.batch_id == bid, Unit.status == "queued", Unit.fence.is_not(None))
        .values(fence=None, available_at=utcnow())
    )


@router.post("/batches/{batch_id}/{action}")
def control(
    batch_id: FileID,
    action: Literal["pause", "resume", "cancel"],
    owner: Owner,
    db: Database,
    request: Request,
):
    batch = owned(db, Batch, owner, batch_id)
    previous, dest = {
        "pause": (("queued", "running"), "paused"),
        "resume": (("paused",), "running"),
        "cancel": (("queued", "running", "paused"), "cancelled"),
    }[action]
    updated = db.execute(
        update(Batch)
        .where(Batch.id == batch.id, Batch.status.in_(previous))
        .values(status=dest)
    )
    if not updated.rowcount:
        raise HTTPException(409, "批次状态已变化，请刷新")
    if dest == "paused":
        withdraw_reservations(db, batch.id)
    if dest == "cancelled":
        db.execute(
            update(Unit)
            .where(Unit.batch_id == batch.id, Unit.status == "queued")
            .values(status="cancelled", fence=None)
        )
    db.commit()
    db.refresh(batch)
    request.app.state.production.wake.set()
    return summary(db, batch)


@router.get("/batches/{batch_id}/items")
def list_units(
    batch_id: FileID,
    owner: Owner,
    db: Database,
    failed: bool = False,
    offset: int = Query(0, ge=0),
    limit: int = Query(30, ge=1, le=100),
):
    owned(db, Batch, owner, batch_id)
    query = db.query(Unit).filter_by(batch_id=batch_id, owner=owner)
    if failed:
        query = query.filter_by(status="failed")
    result = [
        {
            "id": u.id,
            "position": u.position,
            "sku": u.item["product_version"],
            "market": u.item["market"],
            "locale": u.item["locale"],
            "status": u.status,
            "error": u.error,
            "cover_asset_id": u.item.get("cover_asset_id"),
        }
        for u in query.order_by(Unit.position).offset(offset).limit(limit)
    ]
    return {"items": result, "total": query.count()}


@router.get("/batches/{batch_id}/files")
def list_files(
    batch_id: FileID,
    owner: Owner,
    db: Database,
    offset: int = Query(0, ge=0),
    limit: int = Query(24, ge=1, le=100),
):
    owned(db, Batch, owner, batch_id)
    query = db.query(Delivery).filter_by(batch_id=batch_id, owner=owner)
    rows = query.order_by(Delivery.created_at, Delivery.id).offset(offset).limit(limit)
    return {"items": [f.public() for f in rows], "total": query.count()}


@router.get("/deliveries/{file_id}/file", response_class=FileResponse)
def delivery(file_id: FileID, owner: Owner, db: Database, store: Storage):
    item = owned(db, Delivery, owner, file_id)
    db.close()
    return FileResponse(
        store.existing(file_id),
        media_type="video/mp4" if item.info["kind"] == "video" else "image/jpeg",
        filename=item.info["filename"],
        content_disposition_type="inline",
    )


def slug(value):
    return re.sub(r"[^\w-]", "_", value)[:60]


@router.get("/batches/{batch_id}/archive", response_class=StreamingResponse)
def archive(
    batch_id: FileID,
    owner: Owner,
    db: Database,
    store: Storage,
    offset: int = Query(0, ge=0),
    limit: int = Query(500, ge=1, le=500),
):
    batch = owned(db, Batch, owner, batch_id)
    if batch.status in {"running", "queued"}:
        raise HTTPException(409, "请在批次完成或暂停后打包")
    rows = (
        db.query(Delivery)
        .filter_by(batch_id=batch_id, owner=owner)
        .order_by(Delivery.created_at, Delivery.id)
        .offset(offset)
        .limit(limit)
        .all()
    )
    if not rows:
        raise HTTPException(404, "暂无可下载的成品")
    db.close()
    entries = []
    total = 0
    for item in rows:
        path = store.existing(item.id)
        total += path.stat().st_size
        if total > 1024**3:
            raise HTTPException(413, "超过 1 GiB，请分小包下载")
        info = item.info
        name = f"{info['profile']}/{info['position']:05d}_{slug(info['sku'])}_{info['market']}_{info['locale']}/{info['filename']}"
        entries.append((path, name, info))
    # StreamingResponse owns this file until the response completes.
    package = tempfile.SpooledTemporaryFile(max_size=8 * 1024**2, dir=store.root)  # noqa: SIM115
    try:
        with ZipFile(package, "w") as output:
            for path, name, _ in entries:
                output.write(path, name)
            output.writestr(
                "manifest.json",
                json.dumps(
                    [{"path": name, **info} for _, name, info in entries],
                    ensure_ascii=False,
                    indent=2,
                ).encode(),
            )
        package.seek(0)
        return StreamingResponse(
            zip_stream(package),
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="batch-{batch_id[:8]}-{offset + 1}.zip"'
            },
            background=BackgroundTask(package.close),
        )
    except Exception:
        package.close()
        raise
