"""Account-scoped competitor snapshots and tools with explicit data sources."""

import io
import math
import time
from difflib import SequenceMatcher
from functools import lru_cache
from threading import Lock
from typing import Literal

import httpx
import qrcode
from babel import Locale
from babel.core import get_global
from defusedxml import ElementTree
from fastapi import APIRouter, HTTPException, Query, Response
from PIL import Image, ImageOps
from pydantic import Field
from sqlalchemy import JSON, UniqueConstraint, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Mapped, mapped_column

from .auth import Owner
from .schemas import Body, FileID
from .storage import Asset, Database, Owned, Storage, owned, utcnow

router = APIRouter(prefix="/ops")


class Ticket(Owned):
    __tablename__ = "media_tickets"
    tool: Mapped[str]
    title: Mapped[str]
    category: Mapped[str]
    detail: Mapped[str]
    resolved: Mapped[bool] = mapped_column(default=False)

    def public(self):
        return {
            "id": self.id,
            "tool": self.tool,
            "category": self.category,
            "title": self.title,
            "detail": self.detail,
            "resolved": self.resolved,
            "created_at": self.created_at.isoformat() + "Z",
        }


class TicketRequest(Body):
    tool: str = Field(pattern="^[a-z0-9-]{1,64}$")
    category: Literal["问题反馈", "功能建议", "使用咨询"]
    title: str = Field(pattern=r"\S", max_length=80)
    detail: str = Field(pattern=r"\S", max_length=3000)


class TicketStatus(Body):
    resolved: bool


@router.post("/tickets")
def new_ticket(data: TicketRequest, owner: Owner, db: Database):
    row = Ticket(owner=owner, **data.model_dump())
    db.add(row)
    db.commit()
    return row.public()


@router.get("/tickets")
def tickets(
    owner: Owner,
    db: Database,
    resolved: bool | None = None,
    offset: int = Query(0, ge=0),
):
    rows = db.query(Ticket).filter_by(owner=owner)
    if resolved is not None:
        rows = rows.filter_by(resolved=resolved)
    return {
        "items": [
            r.public()
            for r in rows.order_by(Ticket.created_at.desc(), Ticket.id)
            .offset(offset)
            .limit(10)
        ],
        "total": rows.count(),
    }


@router.patch("/tickets/{key}")
def update_ticket(key: FileID, data: TicketStatus, owner: Owner, db: Database):
    row = owned(db, Ticket, owner, key)
    row.resolved = data.resolved
    db.commit()
    return row.public()


class Product(Owned):
    __tablename__ = "media_competitors"
    __table_args__ = (UniqueConstraint("owner", "asin"),)
    asin: Mapped[str]
    title: Mapped[str]
    price: Mapped[float]
    info: Mapped[dict] = mapped_column(JSON)
    samples: Mapped[list] = mapped_column(JSON)
    descriptor: Mapped[list] = mapped_column(JSON)

    def public(self):
        return {
            "id": self.id,
            "asin": self.asin,
            "title": self.title,
            "price": self.price,
            "info": self.info,
            "previous": self.samples[-2] if len(self.samples) > 1 else None,
            "samples": self.samples,
        }


class Details(Body):
    description: str = Field("", max_length=5000)
    rank: int = Field(0, ge=0, le=10**9)
    promotion: str = Field("", max_length=120)
    available: bool = True
    cart: bool = True
    asset_id: FileID | None = None


class Entry(Body):
    asin: str = Field(pattern="^[A-Za-z0-9]{10}$")
    title: str = Field(pattern=r"\S", max_length=500)
    price: float = Field(ge=0, le=1e8, allow_inf_nan=False)
    info: Details


class Lookup(Body):
    asset_id: FileID | None = None
    asin: str = Field("", max_length=10)
    title: str = Field("", max_length=500)


def signature(db, store, owner, aid):
    if not aid:
        return []
    a = owned(db, Asset, owner, aid)
    if a.deleted:
        raise HTTPException(404, "原图已移出资源池")
    with Image.open(store.existing(aid)) as img:
        thumbnail = ImageOps.fit(
            ImageOps.exif_transpose(img).convert("RGB"),
            (9, 9),
            Image.Resampling.LANCZOS,
        )
        return list(thumbnail.tobytes())


@router.get("/products")
def collection(owner: Owner, db: Database):
    return [
        x.public()
        for x in db.scalars(
            select(Product).filter_by(owner=owner).order_by(Product.created_at.desc())
        )
    ]


@router.post("/products")
def submit(entry: Entry, owner: Owner, db: Database, store: Storage):
    asin = entry.asin.upper()
    vector = signature(db, store, owner, entry.info.asset_id)
    item = db.scalar(
        select(Product).filter_by(owner=owner, asin=asin).with_for_update()
    )
    if not item:
        if db.query(Product).filter_by(owner=owner).count() >= 1000:
            raise HTTPException(409, "竞品库最多保存 1000 个商品")
        item = Product(owner=owner, asin=asin, samples=[])
        db.add(item)
    item.title = entry.title
    item.price = entry.price
    item.info = entry.info.model_dump()
    item.descriptor = vector
    item.created_at = utcnow()
    sample = {
        "date": item.created_at.isoformat() + "Z",
        "price": entry.price,
        **entry.info.model_dump(exclude={"description", "asset_id"}),
    }
    item.samples = [*item.samples[-29:], sample]
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "商品正在更新，请刷新后重试") from None
    return item.public()


@router.delete("/products/{pid}")
def remove(pid: FileID, owner: Owner, db: Database):
    db.delete(owned(db, Product, owner, pid))
    db.commit()
    return {"deleted": True}


@router.post("/similar")
def search(body: Lookup, owner: Owner, db: Database, store: Storage):
    if (
        sum(bool(x) for x in (body.asset_id, body.asin.strip(), body.title.strip()))
        != 1
    ):
        raise HTTPException(422, "请选择一种检索方式")
    vector = signature(db, store, owner, body.asset_id)
    query = body.title.strip().casefold()
    if body.asin:
        src = db.scalar(select(Product).filter_by(owner=owner, asin=body.asin.upper()))
        if not src:
            raise HTTPException(404, "请先在竞品监控中录入这个 ASIN")
        query = src.title.casefold()
        vector = src.descriptor
    result = []
    for product in db.scalars(select(Product).filter_by(owner=owner)):
        if body.asin.upper() == product.asin:
            continue
        text = SequenceMatcher(None, query, product.title.casefold()).ratio()
        if vector and product.descriptor:
            visual = 1 - sum(
                abs(a - b) for a, b in zip(vector, product.descriptor, strict=True)
            ) / (255 * len(vector))
            score = visual if not query else (text + visual) / 2
        elif not query:
            continue
        else:
            score = text
        if score > 0:
            result.append({**product.public(), "score": round(score * 100)})
    return sorted(result, key=lambda r: -r["score"])[:50]


@lru_cache(maxsize=1)
def region_data():
    lang = Locale.parse("zh_Hans")
    rows = []
    by_country = get_global("territory_zones")
    for code, name in lang.territories.items():
        if len(code) != 2 or code not in by_country:
            continue
        spoke = get_global("territory_languages").get(code, {})
        languages = sorted(
            spoke,
            key=lambda l: (
                not spoke[l].get("official_status"),
                -spoke[l].get("population_percent", 0),
            ),
        )
        rows.append(
            {
                "code": code,
                "name": name,
                "languages": [
                    {
                        "code": l.replace("_", "-"),
                        "name": lang.languages.get(
                            l, lang.languages.get(l.split("_")[0], l)
                        ),
                    }
                    for l in languages
                    if spoke[l].get("official_status") or l in languages[:2]
                ],
                "zones": [
                    {
                        "tz": tz,
                        "city": lang.time_zones.get(tz, {}).get(
                            "city", tz.split("/")[-1].replace("_", " ")
                        ),
                    }
                    for tz in by_country[code]
                ],
            }
        )
    return rows


@router.get("/regions")
def regions(owner: Owner):
    return region_data()


def read_rates(content):
    root = ElementTree.fromstring(content)
    day = next(e.attrib["time"] for e in root.iter() if "time" in e.attrib)
    rates = {
        e.attrib["currency"]: float(e.attrib["rate"])
        for e in root.iter()
        if "currency" in e.attrib
    }
    if not {"USD", "CNY"} <= rates.keys() or any(
        not math.isfinite(n) or n <= 0 for n in rates.values()
    ):
        raise ValueError
    return {"date": day, "rates": {"EUR": 1, **rates}}


rates_lock = Lock()
cache = {}


@router.get("/rates")
def rates(owner: Owner):
    with rates_lock:
        if cache.get("expires", 0) > time.monotonic():
            return cache["data"]
        try:
            r = httpx.get(
                "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml",
                timeout=6,
                follow_redirects=False,
            )
            r.raise_for_status()
            result = read_rates(r.content)
        except (
            OSError,
            httpx.HTTPError,
            ValueError,
            ElementTree.ParseError,
            StopIteration,
            KeyError,
        ):
            raise HTTPException(
                503, "暂时无法获取欧洲央行汇率，请填写手动汇率"
            ) from None
        cache.update(data=result, expires=time.monotonic() + 3600)
        return result


@router.get("/invite")
def invite(
    owner: Owner, url: str = Query(max_length=600, pattern=r"^https?://[^\s]+$")
):
    image = qrcode.make(url)
    data = io.BytesIO()
    image.save(data, format="PNG")
    return Response(data.getvalue(), media_type="image/png")
