"""Private local movie jobs and their source clips."""

import logging
import re
import shutil
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event, Thread
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import JSON, UniqueConstraint, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from . import film_cloud
from .auth import Owner
from .creations import KEY
from .dispatch import check_revision
from .film_encode import encode, inspect_clip
from .storage import API, Asset, Database, Owned, Storage, Store, new_id, owned, utcnow

router = APIRouter(prefix="/films")
LOG = logging.getLogger(__name__)
VERSION = 1
MODELS = {
    "studio": {
        "name": "精细运镜",
        "images": 50,
        "minimum": 240,
        "maximum": 8000,
        "sounds": 10,
        "seconds": 45,
    },
    "flash": {
        "name": "轻快剪辑",
        "images": 10,
        "minimum": 300,
        "maximum": 6000,
        "sounds": 5,
        "seconds": 30,
    },
}
Tool = Literal[
    "video-creation",
    "product-video-pro",
    "video-replica",
    "video-editing",
    "video-merge",
]
Id = Annotated[str, Field(pattern=r"^[a-f0-9]{32}$")]
MIB = 1024 * 1024


class Source(Owned):
    __tablename__ = "media_film_sources"
    info: Mapped[dict] = mapped_column(JSON)

    def public(self):
        return dict(id=self.id, url=f"{API}/films/sources/{self.id}", **self.info)


class Film(Owned):
    __tablename__ = "media_films"
    __table_args__ = (UniqueConstraint("owner", "key"),)
    key: Mapped[str]
    tool: Mapped[str]
    status: Mapped[str] = mapped_column(default="queued", index=True)
    config: Mapped[dict] = mapped_column(JSON)
    sources: Mapped[list] = mapped_column(JSON)
    width: Mapped[int]
    height: Mapped[int]
    seconds: Mapped[float]
    cuts: Mapped[list] = mapped_column(JSON, default=list)
    error: Mapped[str | None]
    lease: Mapped[datetime] = mapped_column(default=utcnow)
    fence: Mapped[str | None]

    def public(self):
        return {
            "id": self.id,
            "status": self.status,
            "config": self.config,
            "error": self.error,
            "created_at": self.created_at.replace(tzinfo=UTC),
            "width": self.width,
            "height": self.height,
            "seconds": self.seconds,
            "cuts": self.cuts,
            "sources": self.sources,
            "url": f"{API}/films/{self.id}/file"
            if self.status == "succeeded"
            else None,
        }


class Recipe(BaseModel):
    model_config = ConfigDict(
        extra="forbid", allow_inf_nan=False, str_strip_whitespace=True
    )
    tool: Tool
    version: int
    provider_id: Id | None = None
    authorize_cloud: bool = Field(False, strict=True, exclude=True)
    remote_mode: Literal["create", "edit", "extend"] = "create"
    model: Literal["studio", "flash"] = "studio"
    images: list[Id] = Field(default_factory=list, max_length=50)
    clips: list[Id] = Field(default_factory=list, max_length=5)
    sounds: list[Id] = Field(default_factory=list, max_length=10)
    name: str = Field("", max_length=160)
    facts: str = Field("", max_length=5000)
    script: str = Field("", max_length=5000)
    shots: list[Annotated[str, Field(max_length=72)]] = Field(
        default_factory=list, max_length=24
    )
    ratio: Literal["auto", "1:1", "3:4", "4:3", "9:16", "16:9", "21:9"] = "auto"
    quality: Literal[720, 1080] = 720
    duration: int = Field(15, ge=3, le=60)
    audio: bool = True
    captions: bool = True
    retain: bool = True
    rights: bool = False
    platform: str = Field("", max_length=64)
    market: str = Field("", max_length=64)
    audience: str = Field("", max_length=120)
    source: str = Field("", max_length=500)
    effect: Literal["normal", "warm", "mono", "blur", "sharp", "product", "cool"] = (
        "normal"
    )
    start: float = Field(0, ge=0, le=300)
    end: float = Field(0, ge=0, le=300)
    speed: float = Field(1, ge=0.5, le=2)


def require(valid, message):
    if not valid:
        raise HTTPException(422, message)


@router.get("/capabilities")
def capabilities(owner: Owner):
    return {
        "version": VERSION,
        "models": MODELS,
        "cloud": {"url": film_cloud.BASE, "model": film_cloud.MODEL},
    }


@router.post("/upload")
def upload(file: UploadFile, owner: Owner, db: Database, store: Storage):
    name = re.sub(
        r"[\x00-\x1f]", "", re.split(r"[/\\]", file.filename or "")[-1]
    ).strip()[-240:]
    ext = Path(name).suffix.lower()
    require(ext in {".mp4", ".mov", ".mp3", ".wav"}, "请选择 MP4、MOV、MP3 或 WAV 文件")
    video = ext in {".mp4", ".mov"}
    limit = 100 if video else 15
    file.file.seek(0, 2)
    size = file.file.tell()
    file.file.seek(0)
    if size > limit * MIB:
        raise HTTPException(413, f"文件不能超过 {limit} MB")
    key = new_id()
    path = store.path(key)
    try:
        with path.open("xb") as stream:
            shutil.copyfileobj(file.file, stream)
        try:
            meta = inspect_clip(path, ext)
        except (ValueError, RuntimeError):
            raise HTTPException(422, "文件无法解码，请检查文件格式及内容") from None
        if video:
            require(
                0.1 <= meta["seconds"] <= 300
                and min(meta["width"], meta["height"]) >= 16
                and max(meta["width"], meta["height"]) <= 4096,
                "单段视频需为 0.1–300 秒，边长 16–4096 像素",
            )
        else:
            require(2 <= meta["seconds"] <= 45, "音轨需为 2–45 秒")
        item = Source(owner=owner, id=key, info=dict(**meta, size=size, name=name))
        db.add(item)
        db.commit()
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return item.public()


@router.get("/sources/{source_id}", response_class=FileResponse)
def source_file(source_id: str, owner: Owner, db: Database, store: Storage):
    item = owned(db, Source, owner, source_id)
    return FileResponse(store.existing(item.id), media_type=item.info["mime"])


def validate(recipe, owner, db, store):
    r = recipe
    tool = r.tool
    caps = MODELS[r.model]
    creation = tool == "video-creation"
    replica = tool == "video-replica"
    editing = tool == "video-editing"
    merge = tool == "video-merge"
    pro = tool == "product-video-pro"
    count = len(r.clips)
    cloud = bool(r.provider_id)
    if cloud:
        require(r.authorize_cloud, "请明确确认外发内容、服务地址和可能产生的费用")
        require(
            (creation and r.remote_mode == "create")
            or (editing and r.remote_mode in {"edit", "extend"}),
            "请选择云端生成或编辑模式",
        )
        require(bool(r.facts or r.script), "请填写创作要求")
        require(
            r.ratio in ({"16:9", "9:16"} if creation else {"auto", "16:9", "9:16"}),
            "云端仅支持横屏或竖屏",
        )
        require(
            r.duration <= (10 if r.remote_mode == "extend" else 15),
            "请核对云端生成时长",
        )
        require(
            not r.sounds
            and not r.shots
            and r.audio
            and not r.captions
            and r.effect == "normal"
            and not r.start
            and not r.end
            and r.speed == 1,
            "云端任务仅适用模型原声和提示词，请关闭本地剪辑设置",
        )
        film_cloud.resolve(db, store, owner, r.provider_id)
    else:
        require(
            r.remote_mode == "create" and not r.authorize_cloud, "缺少已选择的云端配置"
        )
    require(
        (2 <= count <= 5) if merge else count == int(replica or editing),
        "请核对当前工具要求的视频段数",
    )
    if pro:
        require(r.name, "请填写商品名称")
    if replica:
        require(r.rights, "请确认有权使用参考视频及图片")
        require(len(r.facts) <= 2500, "复刻要求不超过 2500 字")
    if not editing:
        require(r.effect == "normal", "当前工具不支持此滤镜")
    if cloud:
        require(len(r.images) <= 6, "请最多选择 6 张参考图")
    elif editing or merge:
        require(len(r.images) == int(r.effect == "product"), "商品卡片需要一张商品图")
    else:
        maximum = caps["images"] if creation else 5 if replica else 6
        require(1 <= len(r.images) <= maximum, f"请选择 1–{maximum} 张图片")
    require(
        len(r.sounds) <= (caps["sounds"] if creation and r.audio else 0),
        "请核对音轨数量和音频开关",
    )
    images = {
        x.id: x
        for x in db.scalars(
            select(Asset).where(Asset.id.in_(r.images), Asset.owner == owner)
        )
    }
    if set(images) != set(r.images):
        raise HTTPException(404, "图片不存在")
    for img in images.values():
        store.existing(img.id)
        a, b = sorted((img.width, img.height))
        if replica:
            require(
                384 <= a <= b <= 4096 and b <= 2.5 * a,
                "复刻图片边长需为 384–4096，长短边之比 ≤2.5",
            )
        if creation and not cloud:
            require(
                caps["minimum"] <= a <= b <= caps["maximum"] and b <= 8 * a,
                "图片尺寸超出当前运镜方案限制",
            )
    sources = [owned(db, Source, owner, key).public() for key in r.clips + r.sounds]
    for i, s in enumerate(sources):
        store.existing(s["id"])
        require(bool(s["width"]) == (i < count), "素材类型不匹配")
    require(
        sum(s["seconds"] for s in sources[count:]) <= caps["seconds"],
        "所选音轨总时长超出限制",
    )
    seconds = r.duration
    if count:
        first = sources[0]
        if replica:
            a, b = sorted((first["width"], first["height"]))
            require(
                first["size"] <= 50 * MIB
                and 3 <= first["seconds"] <= 60
                and a >= 360
                and b <= 2.5 * a,
                "参考视频需 ≤50 MB，3–60 秒，边长 360–4096，长短边之比 ≤2.5",
            )
            if r.retain:
                seconds = first["seconds"]
        elif editing and cloud:
            require(1 <= first["seconds"] <= 15, "云端视频编辑和延长支持 1–15 秒的短片")
            seconds = first["seconds"] + (
                r.duration if r.remote_mode == "extend" else 0
            )
        elif editing:
            end = r.end or first["seconds"]
            require(r.start + 0.1 <= end <= first["seconds"], "请检查裁剪起点与终点")
            seconds = (end - r.start) / r.speed
        else:
            seconds = sum(s["seconds"] for s in sources)
    require(0.1 <= seconds <= 300, "成片时长需在 0.1–300 秒内")
    require(len(r.shots) <= seconds * 2, "每个分镜至少需要半秒，请减少分镜或延长时长")
    if r.ratio == "auto" and count:
        x, y = sources[0]["width"], sources[0]["height"]
    else:
        x, y = map(int, ("9:16" if r.ratio == "auto" else r.ratio).split(":"))
    scale = min(r.quality / min(x, y), 2560 / max(x, y))
    width, height = [max(2, 2 * round(side * scale / 2)) for side in (x, y)]
    return {"width": width, "height": height, "seconds": seconds, "sources": sources}


def replay(job, config):
    if job.config != config:
        raise HTTPException(409, "同一请求标识不能更改生成参数")
    return job.public()


@router.post("")
def submit(
    body: Recipe, key: KEY, request: Request, owner: Owner, db: Database, store: Storage
):
    config = body.model_dump()
    lookup = select(Film).filter_by(owner=owner, key=key)
    existing = db.scalar(lookup)
    if existing:
        return replay(existing, config)
    if body.provider_id:
        check_revision(db, owner, request)
    if body.version != VERSION:
        raise HTTPException(409, "视频能力已更新，请刷新后再试")
    job = Film(
        owner=owner,
        key=key,
        tool=body.tool,
        config=config,
        **validate(body, owner, db, store),
    )
    db.add(job)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(lookup)
        if not existing:
            raise
        return replay(existing, config)
    request.app.state.film.wake.set()
    return job.public()


@router.get("")
def history(
    owner: Owner,
    db: Database,
    tool: Tool | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(12, ge=1, le=50),
):
    rows = db.query(Film).filter_by(owner=owner)
    if tool:
        rows = rows.filter_by(tool=tool)
    page = rows.order_by(Film.created_at.desc(), Film.id).offset(offset).limit(limit)
    return {"total": rows.count(), "items": [item.public() for item in page]}


@router.get("/{job_id}")
def detail(job_id: str, owner: Owner, db: Database):
    return owned(db, Film, owner, job_id).public()


@router.get("/{job_id}/file", response_class=FileResponse)
def output(job_id: str, owner: Owner, db: Database, store: Storage):
    job = owned(db, Film, owner, job_id)
    if job.status != "succeeded":
        raise HTTPException(404, "成片尚未生成")
    return FileResponse(store.existing(job.id), media_type="video/mp4")


class FilmQueue:
    def __init__(self, store: Store):
        self.store = store
        self.wake = Event()
        self.stop = Event()
        self.thread = Thread(target=self._loop, name="film-render", daemon=True)
        self.thread.start()

    def close(self):
        self.stop.set()
        self.wake.set()
        self.thread.join()

    def _loop(self):
        while not self.stop.is_set():
            self.wake.clear()
            try:
                if self._next():
                    continue
            except Exception as exc:  # noqa: BLE001 - retry after transient store failures
                LOG.error("视频队列异常 %s", type(exc).__name__)
            self.wake.wait(2)

    def _next(self):
        fence = new_id()
        with self.store.session.begin() as db:
            job = db.scalar(
                select(Film)
                .where(Film.status.in_(["queued", "running"]), Film.lease <= utcnow())
                .order_by(Film.lease)
                .limit(1)
            )
            if job is None:
                return False
            if job.status == "running" and job.config.get("provider_id"):
                # An interrupted paid request has unknown outcome. Never claim it again.
                db.execute(
                    update(Film)
                    .where(
                        Film.id == job.id,
                        Film.status == "running",
                        Film.lease == job.lease,
                    )
                    .values(status="failed", fence=None, error=film_cloud.UNCERTAIN)
                )
                return True
            claimed = db.execute(
                update(Film)
                .where(
                    Film.id == job.id,
                    Film.lease == job.lease,
                    Film.status == job.status,
                )
                .values(
                    fence=fence,
                    status="running",
                    lease=utcnow() + timedelta(minutes=20),
                )
            )
            if not claimed.rowcount:
                return False
        path = self.store.path(fence)
        try:
            try:
                if job.config.get("provider_id"):
                    result = film_cloud.generate(self.store, job, path)
                else:
                    cuts = encode(self.store, job, path)
                    result = {"status": "succeeded", "cuts": cuts}
            except Exception as exc:  # noqa: BLE001 - contain decoding failures in the job
                LOG.error("视频合成失败 %s %s", job.id, type(exc).__name__)
                result = {
                    "status": "failed",
                    "error": film_cloud.UNCERTAIN
                    if job.config.get("provider_id")
                    else "无法完成视频，请检查素材、可用空间与时长，或换用 720p 再试",
                }
            with self.store.session.begin() as db:
                saved = db.execute(
                    update(Film)
                    .where(Film.id == job.id, Film.fence == fence)
                    .values(**result, fence=None)
                )
                if saved.rowcount and result["status"] == "succeeded":
                    path.replace(self.store.path(job.id))
        finally:
            path.unlink(missing_ok=True)
        return True
