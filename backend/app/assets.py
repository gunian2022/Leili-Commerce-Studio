import io
import re
from pathlib import Path

from fastapi import APIRouter, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from PIL import Image, ImageOps
from sqlalchemy import select

from .auth import Owner
from .schemas import AssetView, Page, binary_response
from .storage import Asset, Database, Storage, new_id, owned

router = APIRouter()
MAX_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 25_000_000
MAX_EDGE = 12000
TYPES = {
    "PNG": ("image/png", {".png"}),
    "JPEG": ("image/jpeg", {".jpg", ".jpeg"}),
    "WEBP": ("image/webp", {".webp"}),
}


def inspect_image(raw: bytes) -> tuple[str, int, int]:
    with Image.open(io.BytesIO(raw), formats=list(TYPES)) as img:
        if (
            max(img.size) > MAX_EDGE
            or img.width * img.height > MAX_PIXELS
            or getattr(img, "is_animated", False)
        ):
            raise ValueError("不接受动图或超大图")
        fmt = img.format
        img.verify()
    with Image.open(io.BytesIO(raw), formats=[fmt]) as img:
        img.load()
        ImageOps.exif_transpose(img, in_place=True)
        return fmt, img.width, img.height


@router.post("/assets", response_model=AssetView)
def upload(file: UploadFile, owner: Owner, db: Database, store: Storage):
    raw = file.file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "单张图片不能超过 10 MB")
    name = re.sub(r"[\x00-\x1f]", "", re.split(r"[/\\]", file.filename or "")[-1]).strip()[-240:]
    try:
        fmt, w, h = inspect_image(raw)
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        raise HTTPException(
            422, "图片无效。仅支持静态 JPG、PNG、WebP，最多 2500 万像素，长边 ≤12000"
        ) from None
    mime, exts = TYPES[fmt]
    if Path(name).suffix.lower() not in exts or file.content_type not in (
        mime,
        "application/octet-stream",
        None,
    ):
        raise HTTPException(422, "图片后缀或媒体类型与文件内容不一致")
    asset = Asset(owner=owner, id=new_id(), name=name, mime=mime, width=w, height=h)
    path = store.path(asset.id)
    with path.open("xb") as stream:
        stream.write(raw)
    try:
        db.add(asset)
        db.commit()
    except Exception:
        path.unlink(missing_ok=True)
        raise
    return asset.public()


@router.get("/assets", response_model=Page[AssetView])
def assets(
    owner: Owner,
    db: Database,
    q: str = Query("", max_length=200),
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=100),
):
    query = db.query(Asset).filter_by(owner=owner, deleted=False)
    if q.strip():
        query = query.filter(Asset.name.icontains(q.strip(), autoescape=True))
    page = query.order_by(Asset.created_at.desc(), Asset.id).offset(offset).limit(limit)
    return {"items": [a.public() for a in page], "total": query.count()}


@router.get("/assets/{asset_id}", response_model=AssetView)
def metadata(asset_id: str, owner: Owner, db: Database):
    return owned(db, Asset, owner, asset_id).public()


@router.get(
    "/assets/{asset_id}/file",
    response_class=FileResponse,
    responses=binary_response("image/png", "image/webp", "image/jpeg"),
)
def original(asset_id: str, owner: Owner, db: Database, store: Storage):
    asset = owned(db, Asset, owner, asset_id)
    db.close()
    return FileResponse(store.existing(asset.id), media_type=asset.mime)


@router.delete("/assets/{asset_id}")
def hide_asset(asset_id: str, owner: Owner, db: Database):
    owned(db, Asset, owner, asset_id).deleted = True
    db.commit()
    return {"deleted": True}


def ordered_paths(db: Database, store: Storage, owner: Owner, ids: list[str]) -> list[Path]:
    valid = set(db.scalars(select(Asset.id).where(Asset.owner == owner, Asset.id.in_(ids))))
    if valid != set(ids):
        raise HTTPException(404, "找不到已选素材，请重新选择")
    return [store.existing(i) for i in ids]
