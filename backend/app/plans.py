"""Offline, versioned multi-platform estimates. No rendering or publishing actions here."""

import hashlib
import json
from pathlib import Path
from typing import Literal, get_args

from fastapi import APIRouter, HTTPException, Request
from PIL import Image
from pydantic import Field

from .assets import MAX_BYTES, MAX_EDGE, MAX_PIXELS, ordered_paths
from .auth import Owner
from .cloud import ProviderError
from .dispatch import quote
from .providers import resolve_provider
from .render import accent, load_photo
from .schemas import (
    MAX_OUTPUTS,
    AssetIDs,
    Assist,
    Body,
    Brand,
    Count,
    FileID,
    Kind,
    Label,
    Ratio,
    References,
    normalize_references,
)
from .storage import Database, Plan, Storage, owned

router = APIRouter()
PROFILES = json.loads(
    (Path(__file__).resolve().parents[2] / "examples/profiles.json").read_text(
        encoding="utf8"
    )
)
BY_ID = {profile["id"]: profile for profile in PROFILES}


@router.get("/capabilities")
def capabilities(owner: Owner, request: Request):
    cloud = request.app.state.cloud
    return {
        # Namespace browser data only. It must never authorize API calls.
        "draft_scope": hashlib.sha256(f"studio:{owner}".encode()).hexdigest(),
        "profiles": PROFILES,
        "cloud": cloud.images,
        "ai_write": cloud.text,
        "max_assets": 9,
        "max_bytes": MAX_BYTES,
        "max_pixels": MAX_PIXELS,
        "max_edge": MAX_EDGE,
        "max_outputs": MAX_OUTPUTS,
        "ratios": get_args(Ratio),
        "qualities": ["1K", "2K", "4K"],
        "video": True,
        "batch_execution": True,
    }


@router.post("/assist")
def assist(body: Assist, owner: Owner, store: Storage, db: Database, request: Request):
    if body.provider_id and not body.use_cloud:
        raise HTTPException(422, "请确认外发图片和描述")
    paths = ordered_paths(db, store, owner, body.asset_ids)
    cloud = (
        resolve_provider(db, store, owner, body.provider_id)
        if body.provider_id
        else request.app.state.cloud
    )
    db.close()
    if body.use_cloud:
        if not body.provider_id and not cloud.text:
            raise HTTPException(503, "云端文案尚未配置")
        try:
            if body.provider_id:
                return {
                    "text": cloud.assist(
                        body.description, paths, model=cloud.image_model
                    )
                }
            return {"text": cloud.assist(body.description, paths)}
        except ProviderError as exc:
            raise HTTPException(502, str(exc)) from None
    # The offline helper reports observable image properties only.
    lines = [body.description.strip()]
    for index, path in enumerate(paths, 1):
        with Image.open(path) as photo:
            w, h = photo.size
            if photo.getexif().get(274) in (5, 6, 7, 8):
                w, h = h, w
        color = "#{:02X}{:02X}{:02X}".format(*accent(load_photo(path, 256)))
        orientation = "横向" if w > h else "竖向" if h > w else "方形"
        lines.append(
            f"@图{index} 为{orientation}图片（{w} × {h} px），画面参考色 {color}。"
        )
    lines.append("以 @图1 为首要参考，保留商品原有轮廓、配色和可见细节。")
    return {"text": "\n".join(lines).strip()[:2600]}


class Target(Body):
    market: str = Field(pattern="^[A-Z]{2}$")
    locale: str = Field(pattern="^[a-z]{2,3}(-[A-Za-z]{2,8}){0,2}$")


class Product(Body):
    product_version: Label
    name: str = Field("", max_length=160)
    ordered_assets: AssetIDs
    targets: list[Target] = Field(min_length=1, max_length=32)
    dimensions: str = Field("", max_length=200)
    facts: str = Field("", max_length=2600)


class Video(Body):
    provider_id: FileID | None = None
    authorize_cloud: bool = False
    prompt: str = Field("", max_length=600)
    variants: Count
    duration_sec: int = Field(ge=1, le=180)
    generated_clip_sec: int = Field(ge=0, le=180)


def product_description(name, sku, facts):
    """Use the same text for validation, local captions and remote requests."""
    title = name or sku
    if not facts.strip():
        return title
    return facts + "\n" + title if len(facts) + len(title) < 2600 else facts


class Production(Body):
    model: Literal["local", "cloud"]
    provider_id: FileID | None = None
    brand: Brand
    title: str = Field("批量创作", max_length=60, min_length=1)
    music: bool = True


class Preview(Body):
    production: Production | None = None
    items: list[Product] = Field(min_length=1, max_length=5000)
    brand_version: Label
    template_version: Label
    image_counts: dict[Kind, Count]
    video: Video | None = None
    profiles: list[Label] = Field(min_length=1, max_length=32)
    purpose: Literal["organic_export"]


@router.post("/plans")
def preview(
    body: Preview, owner: Owner, db: Database, store: Storage, request: Request
):
    prod = body.production
    if prod:
        if prod.provider_id:
            from .providers import resolve_provider

            if prod.model != "cloud":
                raise HTTPException(422, "仅云端模式可以指定供应商")
            resolve_provider(db, store, owner, prod.provider_id)
        elif prod.model == "cloud" and not request.app.state.cloud.images:
            raise HTTPException(503, "云端绘图尚未配置")
    ai_video = bool(body.video and body.video.provider_id)
    if ai_video:
        from .film_cloud import resolve

        if not prod or not body.video.authorize_cloud:
            raise HTTPException(422, "请先授权视频模型接收商品资料并确认可能产生的费用")
        if body.video.generated_clip_sec != 15 or body.video.duration_sec != 15:
            raise HTTPException(422, "批量云端视频需按每条 15 秒预检")
        resolve(db, store, owner, body.video.provider_id)
    elif body.video and (
        body.video.authorize_cloud
        or body.video.prompt
        or (prod and body.video.generated_clip_sec)
    ):
        raise HTTPException(422, "请先选择视频模型，本地剪辑的生成片段秒数必须为零")

    if (
        len(set(body.profiles)) != len(body.profiles)
        or set(body.profiles) - BY_ID.keys()
    ):
        raise HTTPException(422, "未知或重复的版位")
    profiles = [BY_ID[code] for code in body.profiles]
    films = [p for p in profiles if p["kind"] == "video"]
    pics = len(profiles) - len(films)
    video = body.video
    if bool(pics) != bool(body.image_counts) or bool(films) != bool(video):
        raise HTTPException(422, "请为已选版位配置相应的图片或视频数量")
    if video and (
        video.generated_clip_sec > video.duration_sec
        or any(video.duration_sec != p["duration_sec"] for p in films)
    ):
        raise HTTPException(422, "视频时长与版位不兼容")
    seen, assets, blocked = set(), set(), []
    for index, item in enumerate(body.items, 1):
        targets = {(t.market, t.locale.lower()) for t in item.targets}
        if (
            item.product_version.casefold() in seen
            or len(targets) != len(item.targets)
            or len(set(item.ordered_assets)) != len(item.ordered_assets)
        ):
            raise HTTPException(422, f"第 {index} 行存在重复商品、素材或目标市场语言")
        if prod:
            try:
                if ai_video:
                    for text in (
                        item.name,
                        item.facts,
                        item.dimensions,
                        item.product_version,
                        video.prompt,
                    ):
                        normalize_references(text, min(6, len(item.ordered_assets)))
                References(
                    asset_ids=item.ordered_assets,
                    description=product_description(
                        item.name, item.product_version, item.facts
                    ),
                )
            except ValueError:
                blocked.append(
                    {"row": index, "kind": "reference", "reason": "请检查图片引用"}
                )
        seen.add(item.product_version.casefold())
        assets.update(item.ordered_assets)
        if "size" in body.image_counts and not item.dimensions.strip():
            blocked.append({"row": index, "kind": "size", "reason": "缺商品尺寸"})
        if "comparison" in body.image_counts and not item.facts.strip():
            blocked.append({"row": index, "kind": "comparison", "reason": "缺对比依据"})
    ids = sorted(assets)
    for start in range(0, len(ids), 500):
        ordered_paths(db, store, owner, ids[start : start + 500])
    targets = sum(len(item.targets) for item in body.items)
    variants = video.variants if video else 0
    per_product = sum(body.image_counts.values())
    images = targets * pics * per_product
    videos = targets * len(films) * variants
    image_calls = (
        (images or (0 if ai_video else targets))
        if prod and prod.model == "cloud"
        else 0
    )
    video_calls = videos if ai_video else 0
    calls = image_calls + video_calls
    costs = None
    if calls:
        costs = quote(
            db,
            owner,
            [
                ("image", prod.provider_id, image_calls),
                ("video", video.provider_id if video else None, video_calls),
            ],
        )
        costs.update(image_calls=image_calls, video_calls=video_calls)
        if costs["error"]:
            blocked.append({"row": 0, "kind": "budget", "reason": costs["error"]})
    if prod and (targets > 10000 or images + videos > 50000):
        blocked.append(
            {
                "row": 0,
                "kind": "limit",
                "reason": "每批最多 10000 个商品目标、50000 份文件，请拆批",
            }
        )
    snapshot = {"input": body.model_dump(), "profiles": profiles}
    if prod:
        snapshot.update(
            revision=2,
            blocked=blocked,
            cloud_calls=calls,
            images=images,
            videos=videos,
            quote=costs,
        )
    digest = hashlib.sha256(json.dumps(snapshot, sort_keys=True).encode()).hexdigest()
    plan = Plan(owner=owner, digest=digest, snapshot=snapshot)
    db.add(plan)
    db.commit()
    n = len(seen)
    masters = (images or image_calls) if prod else n * per_product
    timelines = videos if prod else n * variants
    return {
        "plan_id": plan.id,
        "hash": digest,
        "revision": 2 if prod else 1,
        "executable": bool(prod and not blocked),
        "cloud_calls": calls,
        "quote": costs,
        "message": "已保存计划，确认后才会生产"
        if prod
        else "仅预检，不生成、不发布、不计费",
        "blocked": blocked,
        "sku_count": n,
        "sku_targets": targets,
        "images": images,
        "videos": videos,
        "master_images": masters,
        "timelines": timelines,
        "master_count": masters + timelines,
        "delivery_count": images + videos,
        "by_profile": {
            p["id"]: targets * (per_product if p["kind"] == "image" else variants)
            for p in profiles
        },
        "estimated_billing_units": {
            "generated_backgrounds": image_calls
            if prod
            else n * body.image_counts.get("scene", 0),
            "generated_seconds": (videos if ai_video else n * variants)
            * video.generated_clip_sec
            if video
            else 0,
            "voice_tracks": 0 if prod else targets * variants,
        },
        "missing_prices": ["未配置供应商报价"]
        if (costs and costs["upper_minor"] is None) or not prod
        else [],
    }


@router.get("/plans/{plan_id}")
def saved_plan(plan_id: FileID, owner: Owner, db: Database):
    """Return the immutable input and profile versions used for an estimate."""
    plan = owned(db, Plan, owner, plan_id)
    return {
        "plan_id": plan.id,
        "hash": plan.digest,
        "revision": plan.snapshot.get("revision", 1),
        "snapshot": plan.snapshot,
    }
