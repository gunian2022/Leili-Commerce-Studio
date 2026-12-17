"""Submission, history and authenticated downloads."""

import tempfile
from datetime import date, datetime, time, timedelta
from typing import Annotated
from zipfile import ZipFile

from fastapi import APIRouter, Header, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload
from starlette.background import BackgroundTask

from .assets import ordered_paths
from .auth import Owner
from .dispatch import check_revision
from .schemas import Create, Download, JobView, Page, binary_response
from .storage import Database, Job, Output, Storage, owned

router = APIRouter()
KEY = Annotated[
    str,
    Header(alias="Idempotency-Key", min_length=1, max_length=128, pattern=r"^[!-~]+$"),
]


def replay(existing: Job, config: dict):
    if existing.config != config:
        raise HTTPException(409, "幂等键已用于不同的生成参数")
    return existing.public()


@router.post("/creations", response_model=JobView)
def submit(
    body: Create, key: KEY, request: Request, owner: Owner, db: Database, store: Storage
):
    config = body.model_dump()
    lookup = select(Job).filter_by(owner=owner, key=key)
    existing = db.scalar(lookup)
    if existing:
        return replay(existing, config)
    if body.model == "cloud":
        check_revision(db, owner, request)
    ordered_paths(db, store, owner, body.asset_ids)
    if body.provider_id:
        from .providers import resolve_provider

        resolve_provider(db, store, owner, body.provider_id)
    elif body.model == "cloud" and not request.app.state.cloud.images:
        raise HTTPException(503, "云端绘图尚未配置")
    job = Job(
        owner=owner,
        key=key,
        config=config,
        total=body.settings.total(),
        description=body.description,
        outputs=[],
    )
    db.add(job)
    try:
        db.commit()
    except IntegrityError:
        # Another request may have won the (account, key) race.
        db.rollback()
        existing = db.scalar(lookup)
        if not existing:
            raise
        return replay(existing, config)
    request.app.state.queue.wake.set()
    return job.public()


@router.get("/creations/{job_id}", response_model=JobView)
def creation(job_id: str, owner: Owner, db: Database):
    return owned(db, Job, owner, job_id).public()


@router.get("/creations", response_model=Page[JobView])
def history(
    owner: Owner,
    db: Database,
    q: str = Query("", max_length=200),
    start: date | None = None,
    end: date | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
):
    if start and end and start > end:
        raise HTTPException(422, "开始日期不能晚于结束日期")
    query = db.query(Job).filter_by(owner=owner)
    if q.strip():
        query = query.filter(
            or_(
                Job.description.icontains(q.strip(), autoescape=True),
                Job.id.icontains(q.strip(), autoescape=True),
            )
        )
    if start and start > date.min:
        query = query.filter(
            Job.created_at >= datetime.combine(start, time.min) - timedelta(hours=8)
        )
    if end:
        query = query.filter(Job.created_at < datetime.combine(end, time(hour=16)))
    page = query.options(selectinload(Job.outputs)).order_by(
        Job.created_at.desc(), Job.id
    )
    return {
        "total": query.count(),
        "items": [j.public() for j in page.offset(offset).limit(limit)],
    }


@router.get(
    "/outputs/{output_id}/file",
    response_class=FileResponse,
    responses=binary_response("image/png"),
)
def output_file(output_id: str, owner: Owner, db: Database, store: Storage):
    item = db.scalar(
        select(Output).join(Job).where(Output.id == output_id, Job.owner == owner)
    )
    if not item:
        raise HTTPException(404, "图片不存在")
    db.close()
    return FileResponse(
        store.existing(item.id),
        media_type="image/png",
        filename=f"{item.kind}-{item.id[:8]}.png",
        content_disposition_type="inline",
    )


def zip_stream(file):
    try:
        while data := file.read(128 * 1024):
            yield data
    finally:
        file.close()


@router.post(
    "/downloads",
    response_class=StreamingResponse,
    responses=binary_response("application/zip"),
)
def download(body: Download, owner: Owner, db: Database, store: Storage):
    jobs = db.scalars(
        select(Job)
        .options(selectinload(Job.outputs))
        .where(Job.owner == owner, Job.id.in_(body.ids))
    )
    selected = {j.id: j for j in jobs}
    if set(body.ids) != selected.keys():
        raise HTTPException(404, "任务不存在")
    files = []
    total = 0
    for job_id in dict.fromkeys(body.ids):
        job = selected[job_id]
        if job.status != "succeeded" or len(job.outputs) != job.total:
            raise HTTPException(409, "只能打包已完成的任务")
        for item in job.outputs:
            file = store.existing(item.id)
            total += file.stat().st_size
            if total > 1024**3:
                raise HTTPException(413, "压缩包将超过 1 GB，请分批下载")
            files.append((file, f"{job_id}/{item.position + 1:02}-{item.kind}.png"))
    db.close()
    # PNG files are already compressed. Spill large archives to disk before streaming.
    # The response owns the file and closes it after the final chunk.
    archive = tempfile.SpooledTemporaryFile(max_size=8 * 1024**2, dir=store.root)  # noqa: SIM115
    try:
        with ZipFile(archive, "w") as output:
            for path, arcname in files:
                output.write(path, arcname)
        size = archive.tell()
        archive.seek(0)
        return StreamingResponse(
            zip_stream(archive),
            media_type="application/zip",
            headers={
                "Content-Disposition": 'attachment; filename="studio.zip"',
                "Content-Length": str(size),
            },
            background=BackgroundTask(archive.close),
        )
    except Exception:
        archive.close()
        raise
