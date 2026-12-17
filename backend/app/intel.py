"""Account-scoped writing, conversation and reference comparison endpoints."""

import re
from datetime import UTC
from pathlib import Path
from typing import Annotated, ClassVar, Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, Form, HTTPException, Query, Request, UploadFile
from pydantic import Field, ValidationError
from sqlalchemy import JSON, select
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.orm.exc import StaleDataError

from .assets import MAX_BYTES
from .auth import Owner
from .imports import lookup, rows
from .intel_ocr import Ocr, transcribe
from .intel_risk import SCOPE, check_terms, compare_images, term_index, words_report
from .intel_text import PROMPTS, draft, local, remote
from .schemas import Body, FileID
from .storage import Database, Owned, Storage, owned, utcnow

router = APIRouter(prefix="/intel")
Tool = Literal[
    "selling",
    "copy",
    "chat",
    "listing",
    "translate",
    "batch-copy",
    "trademark",
    "image-mark",
    "batch-risk",
    "patent",
    "copyright",
    "agent",
]
BATCH = {"batch-copy", "batch-risk"}
CONVERSATION = {"agent", "chat"}


class Params(Body):
    tool: Tool
    engine: str = Field(default="local", pattern="^(local|cloud|[0-9a-f]{32})$")
    consent: bool = False
    intent: Literal["image", "video", "set"] = "image"
    mode: Literal["text", "image"] = "text"
    title: str = Field(default="", max_length=500)
    body: str = Field(default="", max_length=5000)
    keywords: str = Field(default="", max_length=500)
    instructions: str = Field(default="", max_length=1000)
    competitors: list[Annotated[str, Field(max_length=2500)]] = Field(
        default_factory=list, max_length=4
    )
    platform: str = Field(default="Amazon", max_length=40)
    language: str = Field(default="中文", max_length=32)
    source: str = Field(default="自动识别", max_length=32)
    strategy: Literal["search", "brief", "balanced"] = "balanced"
    name: str = Field(default="", max_length=64)
    terms: str = Field(default="", max_length=12000)
    check: bool = False
    asset: FileID | None = None
    refs: list[FileID] = Field(default_factory=list, max_length=20)
    thread: FileID | None = None
    version: int = Field(default=0, ge=0)


class IntelHistory(Owned):
    __tablename__ = "media_intel_history"
    tool: Mapped[str]
    name: Mapped[str]
    mode: Mapped[str]
    platform: Mapped[str]
    total: Mapped[int]
    status: Mapped[str]
    payload: Mapped[dict] = mapped_column(JSON, deferred=True)
    version: Mapped[int] = mapped_column(nullable=False)
    __mapper_args__: ClassVar = {"version_id_col": version}

    def summary(self):
        return {
            "id": self.id,
            "name": self.name,
            "tool": self.tool,
            "mode": self.mode,
            "platform": self.platform,
            "total": self.total,
            "status": self.status,
            "version": self.version,
            "created_at": self.created_at.replace(tzinfo=UTC),
        }

    def detail(self):
        return {**self.summary(), **self.payload}


@router.get("/history")
def history(tool: Tool, db: Database, owner: Owner):
    query = (
        select(IntelHistory)
        .filter_by(owner=owner, tool=tool)
        .order_by(IntelHistory.created_at.desc())
    )
    return [x.summary() for x in db.scalars(query)]


@router.get("/history/{key}")
def detail(key: FileID, db: Database, owner: Owner):
    return owned(db, IntelHistory, owner, key).detail()


@router.delete("/history/{key}")
def delete(key: FileID, db: Database, owner: Owner):
    db.delete(owned(db, IntelHistory, owner, key))
    db.commit()
    return {"deleted": True}


@router.get("/product")
def product(db: Database, owner: Owner, q: str = Query(min_length=1, max_length=2000)):
    from .ops import Product

    value = q.strip().upper()
    if not re.fullmatch(r"[A-Z0-9]{10}", value):
        try:
            link = urlsplit(value)
            if link.scheme != "https" or not re.fullmatch(
                r"(?:[a-z0-9-]+\.)*amazon\.[a-z.]+", link.hostname or ""
            ):
                raise ValueError
            value = re.search(r"/(?:DP|GP/PRODUCT)/([A-Z0-9]{10})(?:/|$)", link.path)[1]
        except (ValueError, TypeError):
            raise HTTPException(
                422, "请输入 10 位 ASIN 或 Amazon 商品详情链接"
            ) from None
    row = db.scalar(
        select(Product)
        .filter_by(owner=owner, asin=value)
        .order_by(Product.created_at.desc())
    )
    if row is None:
        raise HTTPException(404, "本地没有该 ASIN，请先在竞品监控保存商品资料")
    return {
        "title": row.title,
        "body": row.info.get("description", "") or "",
        "asin": value,
    }


def save(db, owner, p, report, entry=None):
    if entry is None:
        name = (
            p.name.strip()
            or p.title.strip()
            or p.body.strip()
            or report.get("text", "")
        )
        entry = IntelHistory(
            owner=owner,
            tool=p.tool,
            name=name.split("\n")[0][:64] or "报告",
            mode=p.mode,
            platform=p.platform,
        )
        db.add(entry)
    entry.created_at = utcnow()
    entry.payload = {
        "params": p.model_dump(exclude={"consent", "thread", "version"}),
        **report,
    }
    results = report.get("rows") or report.get("turns") or [report]
    entry.total = len(results)
    failed = sum(bool(row.get("error")) for row in results)
    entry.status = (
        "failed" if failed == entry.total else "partial" if failed else "done"
    )
    try:
        db.commit()
    except StaleDataError:
        raise HTTPException(409, "会话已更新，请重新打开历史记录") from None
    return entry.detail()


def validate_copy(p):
    limit = {"selling": 3000, "copy": 2500, "batch-copy": 2500}.get(p.tool, 5000)
    if len(p.body) > limit or len(p.title) > 500 or len(p.keywords) > 500:
        raise HTTPException(422, f"标题与关键词各限 500 字，正文限 {limit} 字")
    if not p.body.strip() and not (
        p.tool in {"copy", "trademark", "batch-copy", "batch-risk"} and p.title.strip()
    ):
        raise HTTPException(422, "请填写正文或商品信息")
    if p.tool == "selling" and not re.search(r"\w", p.body):
        raise HTTPException(422, "请填写具体卖点")
    if (
        p.engine == "local"
        and p.tool in {"listing", "translate", "copy", "batch-copy"}
        and p.language not in {"中文", "英语"}
    ):
        raise HTTPException(422, "本地仅支持中文和英语")


@router.post("/run")
def run(p: Params, request: Request, db: Database, owner: Owner, store: Storage):
    if p.tool in BATCH:
        raise HTTPException(422, "请从批量入口上传表格")
    entry = None
    if p.tool in PROMPTS:
        validate_copy(p)
        turns = []
        if p.thread:
            entry = owned(db, IntelHistory, owner, p.thread)
            if (
                p.tool not in CONVERSATION
                or entry.tool != p.tool
                or p.version != entry.version
            ):
                raise HTTPException(409, "会话已更新，请重新打开历史记录")
            turns = entry.payload["turns"]
            if len(turns) >= 50:
                raise HTTPException(422, "本会话已有 50 轮，请开启新对话")
        if p.engine == "local":
            report = local(p, turns)
        else:
            report = remote(p, turns, db, store, owner, request.app.state.cloud)
            if entry is not None:
                db.add(entry)
        if p.tool in CONVERSATION:
            report["turns"] = [
                *turns,
                {"prompt": p.body, "answer": report["text"], "intent": p.intent},
            ]
    elif p.tool == "trademark":
        validate_copy(p)
        report = words_report(p.title + "\n" + p.body, term_index(p.terms))
    else:
        if not p.asset:
            raise HTTPException(422, "请选择一张待检图片")
        report = compare_images(db, store, owner, p)(p.asset)
    return save(db, owner, p, report, entry)


COLUMNS = {
    "编号": "sku",
    "标题": "title",
    "商品名称": "title",
    "卖点": "body",
    "描述": "body",
    "关键词": "keywords",
    "图片": "asset",
}


def table(raw, ext, limit, columns):
    labels = None
    values = []
    for n, row in enumerate(rows(raw, ext), 1):
        if n > 50000 or len(row) > 32:
            raise HTTPException(413, "表格过大，请移除空白行或多余列")
        row = [v.strip() for v in row]
        if not any(row):
            continue
        if labels is None:
            labels = [COLUMNS.get(v, v.lower()) for v in row]
            if not columns.intersection(labels) or len(labels) != len(set(labels)):
                raise HTTPException(422, "表头缺少必要字段或重复，请下载对应模板")
            continue
        if len(values) >= limit:
            raise HTTPException(413, f"单批最多 {limit} 条非空数据")
        if any(row[len(labels) :]) or any(len(v) > 5000 for v in row):
            raise HTTPException(422, f"第 {n} 行字段超过 5000 字或超出表头范围")
        values.append((n, dict(zip(labels, row, strict=False))))
    if not values:
        raise HTTPException(422, "没有非空数据行")
    return values


@router.post("/ocr")
def ocr(task: Ocr, owner: Owner, db: Database, store: Storage):
    return transcribe(task, owner, db, store)


class ImageInput(Body):
    row: int = Field(ge=1, le=50000)
    asset: FileID | None
    sku: str = Field(max_length=5000)
    title: str = Field(max_length=5000)
    body: str = Field(max_length=5000)


class Review(Body):
    params: Params
    items: list[ImageInput] = Field(min_length=1, max_length=200)


def read_input(file, risk, image):
    raw = file.file.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "文件不能超过 10 MB")
    try:
        return table(
            raw,
            Path(file.filename or "").suffix.lower(),
            200 if risk else 5000,
            {"asset"} if image else {"title", "body"},
        )
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001 - malformed OOXML raises parser-specific errors
        raise HTTPException(422, "无法读取文件，请使用 CSV 或 XLSX 模板") from None


def preview(db, owner, data):
    names = lookup(db, owner, {r.get("asset", "") for _, r in data}, {})
    return [
        ImageInput(
            row=n,
            asset=names.get(item.get("asset", "")),
            sku=item.get("sku", ""),
            title=item.get("asset", ""),
            body=item.get("body", ""),
        )
        for n, item in data
    ]


@router.post("/image-inputs")
def image_inputs(file: UploadFile, owner: Owner, db: Database):
    return preview(db, owner, read_input(file, True, True))


@router.post("/image-check")
def image_check(review: Review, owner: Owner, db: Database, store: Storage):
    p = review.params
    if (
        p.tool != "batch-risk"
        or p.mode != "image"
        or p.engine != "local"
        or not p.name.strip()
    ):
        raise HTTPException(422, "请填写图片商标批次名称")
    if not p.refs and not (
        p.terms.strip() and any(item.body.strip() for item in review.items)
    ):
        raise HTTPException(422, "请选择参考图，或先填写图中文字和商标参考词")
    compare = compare_images(db, store, owner, p)
    results = []
    for item in review.items:
        result = {
            "row": item.row,
            "title": item.title,
            "sku": item.sku,
            "hits": [],
            "text": "",
            "error": "",
        }
        try:
            if not item.asset:
                raise HTTPException(422, "图片缺失或重名，请使用资源 ID")
            if not p.refs and not item.body.strip():
                raise HTTPException(422, "该行缺少文字和参考图，未完成比对")
            result.update(compare(item.asset, item.body))
        except HTTPException as exc:
            result["error"] = exc.detail
        results.append(result)
    return save(db, owner, p, {"rows": results, "notes": SCOPE})


@router.post("/batch")
def batch(
    file: UploadFile,
    params: Annotated[str, Form()],
    owner: Owner,
    db: Database,
    store: Storage,
):
    try:
        p = Params.model_validate_json(params)
    except ValidationError:
        raise HTTPException(422, "请检查任务名称、词表长度和批量设置") from None
    if (
        p.tool not in BATCH
        or p.engine != "local"
        or not p.name.strip()
        or (p.mode == "image" and p.tool != "batch-risk")
    ):
        raise HTTPException(422, "请填写任务名称并选择本地批量工具")
    risk = p.tool == "batch-risk"
    image = p.mode == "image"
    data = read_input(file, risk, image)
    if image:
        return image_check(
            Review(params=p, items=preview(db, owner, data)), owner, db, store
        )
    index = term_index(p.terms) if risk or p.check else []
    results = []
    for n, item in data:
        title = item.get("title", "")
        row = {
            "row": n,
            "title": title,
            "sku": item.get("sku", ""),
            "hits": [],
            "text": "",
            "error": "",
        }
        try:
            current = p.model_copy(
                update={
                    "title": title,
                    "body": item.get("body", ""),
                    "keywords": item.get("keywords", ""),
                }
            )
            validate_copy(current)
            if risk:
                row.update(words_report(title + " " + current.body, index))
            else:
                row["text"] = draft(current)
                row["hits"] = check_terms(row["text"], index)
        except HTTPException as exc:
            row["error"] = exc.detail
        results.append(row)
    return save(
        db,
        owner,
        p,
        {
            "rows": results,
            "notes": SCOPE
            if risk or p.check
            else "本地模板按原文整理，请核对语言和事实。",
        },
    )
