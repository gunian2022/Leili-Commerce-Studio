"""Account-scoped admission, routing and estimated spend for media generation."""

import os
import random
import time
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import Field, model_validator
from sqlalchemy import (
    JSON,
    BigInteger,
    Index,
    String,
    UniqueConstraint,
    func,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Mapped, mapped_column

from .auth import Owner
from .cloud import ProviderError, SafeRetry
from .providers import Provider, resolve_provider
from .schemas import Body
from .storage import Base, Database, Owned, new_id, owned, utcnow

router = APIRouter(prefix="/dispatch")
Kind = Literal["image", "video"]
ProviderID = Annotated[str, Field(pattern="^(default|[0-9a-f]{32})$")]


class AdmissionStopped(ProviderError):
    """Batch halted before a single request was attempted."""


class Route(Body):
    provider_id: ProviderID
    fallback_ids: list[ProviderID] = Field(default_factory=list, max_length=3)
    price_minor: int = Field(0, ge=0, le=100_000_000)
    kind: Kind

    @model_validator(mode="after")
    def unique(self):
        if len({self.provider_id, *self.fallback_ids}) != 1 + len(self.fallback_ids):
            raise ValueError("主模型与备用模型不能重复")
        return self


class Policy(Body):
    revision: int = Field(0, ge=0, le=2_147_483_647)
    workers: int = Field(3, ge=1, le=16)
    cloud_limit: int = Field(1, ge=1, le=8)
    retries: int = Field(0, ge=0, le=3)
    daily_minor: int = Field(0, ge=0, le=1_000_000_000_000)
    currency: Literal["CNY", "USD"] = "CNY"
    routes: list[Route] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def distinct(self):
        if len({x.provider_id for x in self.routes}) != len(self.routes):
            raise ValueError("每个模型只能配置一条规则")
        return self


class Settings(Base):
    __tablename__ = "media_dispatch_settings"
    owner: Mapped[str] = mapped_column(String(128), primary_key=True)
    data: Mapped[dict] = mapped_column(JSON)
    changed: Mapped[datetime] = mapped_column(default=utcnow)


class Spend(Base):
    """Usage counter is updated under the settings lock. Includes open reservations."""

    __tablename__ = "media_dispatch_days"
    owner: Mapped[str] = mapped_column(String(128), primary_key=True)
    day: Mapped[str] = mapped_column(String(10), primary_key=True)
    amount: Mapped[int] = mapped_column(BigInteger, default=0)


class Cooldown(Base):
    """Retry-After is shared across workers and survives restarts."""

    __tablename__ = "media_dispatch_cooldowns"
    owner: Mapped[str] = mapped_column(String(128), primary_key=True)
    provider_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    until: Mapped[datetime]


class Attempt(Owned):
    __tablename__ = "media_dispatch_events"
    __table_args__ = (
        UniqueConstraint("owner", "task", "attempt"),
        Index("media_dispatch_by_date", "owner", "created_at"),
        Index("media_dispatch_active", "owner", "state", "created_at"),
    )
    provider_id: Mapped[str]
    kind: Mapped[str]
    state: Mapped[str]
    reason: Mapped[str]
    amount_minor: Mapped[int]
    attempt: Mapped[int]
    switched: Mapped[bool]
    task: Mapped[str]
    currency: Mapped[str]


def lock_owner(db, owner):
    # A single DB row orders budget reservations and unit claims on both databases.
    insert = sqlite_insert if db.get_bind().dialect.name == "sqlite" else pg_insert
    stmt = insert(Settings).values(
        owner=owner, data=Policy().model_dump(), changed=utcnow()
    )
    db.execute(stmt.on_conflict_do_nothing(index_elements=["owner"]))
    return db.scalar(
        select(Settings)
        .filter_by(owner=owner)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def limits(db, owner):
    row = db.get(Settings, owner)
    return (row.data["workers"], row.data["cloud_limit"]) if row else (3, 1)


def get_policy(db, owner):
    row = db.get(Settings, owner)
    return Policy.model_validate(row.data) if row else Policy()


def day_of(moment):
    return moment.date().isoformat()


def usage(db, owner):
    row = db.get(Spend, (owner, day_of(utcnow())), populate_existing=True)
    return row.amount if row else 0


def quote(db, owner, requests):
    """Price the most expensive reachable model, once per logical request."""
    p = get_policy(db, owner)
    rules = {r.provider_id: r for r in p.routes}
    upper = 0
    missing = False
    destinations = []
    calls = 0
    for kind, primary, count in requests:
        if not count:
            continue
        calls += count
        primary = primary or "default"
        route = rules.get(primary)
        ids = [primary] + (route.fallback_ids[: p.retries] if route else [])
        prices = []
        for pid in ids:
            dest = owned(db, Provider, owner, pid) if pid != "default" else None
            price = (
                rules[pid].price_minor
                if pid in rules and rules[pid].kind == kind
                else 0
            )
            prices.append(price)
            missing |= not price
            destinations.append(
                {
                    "kind": kind,
                    "name": dest.name if dest else "服务器默认模型",
                    "url": dest.base_url if dest else "",
                    "model": dest.model if dest else "",
                    "fallback": pid != primary,
                    "price_minor": price,
                }
            )
        upper += max(prices) * count
    remaining = max(0, p.daily_minor - usage(db, owner)) if p.daily_minor else None
    error = ""
    if p.daily_minor and missing:
        error = "已开启日预算，请在生产调度中补齐所有可用模型的单价"
    elif remaining is not None and upper > remaining:
        error = "预估费用超过今日剩余预算，请调整批次或预算"
    return {
        "revision": p.revision,
        "currency": p.currency,
        "upper_minor": None if missing else upper,
        "remaining_minor": remaining,
        "max_attempts": calls * (1 + p.retries),
        "destinations": destinations,
        "error": error,
    }


def validate_quote(db, owner, snap):
    if not snap.get("cloud_calls"):
        return
    q = snap.get("quote") or {}
    row = lock_owner(db, owner)
    p = Policy.model_validate(row.data)
    if q.get("revision", 0) != p.revision:
        raise HTTPException(409, "模型调度或价格已变更，请重新预检后确认")
    if p.daily_minor and (
        q.get("upper_minor") is None
        or usage(db, owner) + q["upper_minor"] > p.daily_minor
    ):
        raise HTTPException(409, "今日剩余预算不足，请重新预检")


def worker_cap():
    try:
        return min(16, max(1, int(os.getenv("MEDIA_BATCH_WORKERS", "4"))))
    except ValueError:
        return 4


def active(owner, now):
    return (
        Attempt.owner == owner,
        Attempt.state == "started",
        Attempt.created_at >= now - timedelta(minutes=20),
    )


def report(db, owner):
    from .batches import Unit

    now = utcnow()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    today = (Attempt.owner == owner, Attempt.created_at >= start)
    counts = dict(
        db.execute(
            select(Unit.status, func.count())
            .filter_by(owner=owner)
            .group_by(Unit.status)
        ).all()
    )
    metrics = {key: counts.get(key, 0) for key in ("queued", "running", "failed")}
    metrics.update(
        worker_cap=worker_cap(),
        day=day_of(now),
        active_cloud=db.scalar(
            select(func.count(Attempt.id)).where(*active(owner, now))
        ),
        charged_minor=0,
        held_minor=0,
        calls=0,
        retried=0,
        switched=0,
        blocked=0,
        unpriced=0,
    )
    rows = db.execute(
        select(
            Attempt.state,
            Attempt.switched,
            Attempt.attempt,
            Attempt.amount_minor,
            func.count(),
        )
        .where(*today)
        .group_by(
            Attempt.state, Attempt.switched, Attempt.attempt, Attempt.amount_minor
        )
    )
    for state, switched, number, amount, n in rows:
        if state == "blocked":
            metrics["blocked"] += n
            continue
        metrics["calls"] += n
        if state != "rejected":
            metrics["held_minor" if state == "started" else "charged_minor"] += (
                amount * n
            )
            if amount == 0:
                metrics["unpriced"] += n
        if switched:
            metrics["switched"] += n
        if number > 1:
            metrics["retried"] += n
    events = [
        {
            "id": e.id,
            "created_at": e.created_at.replace(tzinfo=UTC),
            "provider_id": e.provider_id,
            "kind": e.kind,
            "state": e.state,
            "reason": e.reason,
            "amount_minor": e.amount_minor,
            "attempt": e.attempt,
            "switched": e.switched,
            "task": e.task,
        }
        for e in db.scalars(
            select(Attempt)
            .where(*today)
            .order_by(Attempt.created_at.desc(), Attempt.id)
            .limit(50)
        )
    ]
    return {"policy": get_policy(db, owner), "metrics": metrics, "events": events}


@router.get("")
def dashboard(db: Database, owner: Owner):
    return report(db, owner)


@router.put("")
def save_policy(data: Policy, db: Database, owner: Owner, request: Request):
    from .film_cloud import BASE, MODEL

    row = lock_owner(db, owner)
    if row.data["revision"] != data.revision:
        raise HTTPException(409, "设置已在别处更新，请刷新后重试")
    start = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
    if row.data["currency"] != data.currency and db.scalar(
        select(Attempt.id)
        .where(
            Attempt.owner == owner,
            Attempt.created_at >= start,
            Attempt.state != "blocked",
        )
        .limit(1)
    ):
        raise HTTPException(409, "今日已有调用记录，次日 UTC 零点后才能更改币种")
    for r in data.routes:
        for pid in [r.provider_id, *r.fallback_ids]:
            if pid == "default":
                if r.kind != "image" or not request.app.state.cloud.images:
                    raise HTTPException(422, "服务器默认图片模型未配置")
                continue
            provider = owned(db, Provider, owner, pid)
            valid_video = (
                provider.kind == "gemini"
                and provider.base_url == BASE
                and provider.model == MODEL
            )
            if (r.kind == "video" and not valid_video) or (
                r.kind == "image" and provider.model == MODEL
            ):
                raise HTTPException(422, "模型用途不匹配，请核对图片与视频模型")
    data.revision += 1
    row.data = data.model_dump()
    row.changed = utcnow()
    db.commit()
    return report(db, owner)


def _reserve(store, job, kind, primary, task, number, revision, previous):
    owner = job.owner
    with store.session.begin() as db:
        row = lock_owner(db, owner)
        p = Policy.model_validate(row.data)
        now = utcnow()
        if getattr(job, "batch_id", None):
            from .batches import Batch

            state = db.scalar(
                select(Batch.status).filter_by(id=job.batch_id, owner=owner)
            )
            if state not in ("running", "queued"):
                if number == 1:
                    raise AdmissionStopped("批次已暂停或取消，停止外发")
                raise ProviderError("批次已暂停或取消，停止外发")
        if revision is not None and p.revision != revision:
            raise ProviderError("调度设置已变化，停止自动重试")
        if db.scalar(
            select(Attempt.id).filter_by(owner=owner, task=task, attempt=number)
        ):
            raise ProviderError("此生成请求已登记，请核对调度记录，避免重复计费")
        # A change cannot opt an earlier task into sending materials to a new destination.
        current = not p.revision or getattr(job, "created_at", now) >= row.changed
        routes = {r.provider_id: r for r in p.routes if r.kind == kind}
        ids = [primary]
        if current and primary in routes:
            ids += routes[primary].fallback_ids[: p.retries]
        # Do not probe a rate-limited provider on every new SKU, or turn back
        # to an earlier route mid-request if its cooldown happens to expire.
        index = min(ids.index(previous) + 1, len(ids) - 1) if previous else 0
        cooling = dict(
            db.execute(
                select(Cooldown.provider_id, Cooldown.until).where(
                    Cooldown.owner == owner,
                    Cooldown.provider_id.in_(ids),
                    Cooldown.until > now,
                )
            ).all()
        )
        selectable = next((pid for pid in ids[index:] if pid not in cooling), None)
        if not selectable and min(
            cooling[pid] for pid in ids[index:]
        ) <= now + timedelta(seconds=5):
            return None
        pid = selectable or ids[index]
        amount = routes[pid].price_minor if pid in routes else 0
        db.execute(
            update(Attempt)
            .where(
                Attempt.owner == owner,
                Attempt.state == "started",
                Attempt.created_at < now - timedelta(minutes=20),
            )
            .values(state="uncertain", reason="请求中断，待核对用量")
        )
        if (
            db.scalar(select(func.count(Attempt.id)).where(*active(owner, now)))
            >= p.cloud_limit
        ):
            return None
        day = day_of(now)
        counter = db.get(Spend, (owner, day))
        if not counter:
            counter = Spend(owner=owner, day=day, amount=0)
            db.add(counter)
        error = ""
        if p.daily_minor and not amount:
            error = "已启用预算，模型缺少单价"
        elif p.daily_minor and counter.amount + amount > p.daily_minor:
            error = "今日预算不足，已阻止调用"
        elif not selectable:
            error = "模型仍在限流等待期，已阻止请求"
        event = Attempt(
            id=new_id(),
            owner=owner,
            created_at=now,
            provider_id=pid,
            kind=kind,
            task=task,
            attempt=number,
            switched=(previous or primary) != pid,
            currency=p.currency,
            amount_minor=amount,
            state="blocked" if error else "started",
            reason=error or "已预留额度",
        )
        db.add(event)
        if not error:
            counter.amount += amount
    if error:
        raise ProviderError(error)
    return event, p.revision, p.retries if current else 0, ids


def _finish(store, event, state, reason, retry_after=0):
    with store.session.begin() as db:
        lock_owner(db, event.owner)
        changed = db.execute(
            update(Attempt)
            .where(Attempt.id == event.id, Attempt.state == "started")
            .values(state=state, reason=reason)
        )
        if changed.rowcount and state == "rejected":
            counter = db.get(Spend, (event.owner, day_of(event.created_at)))
            counter.amount -= event.amount_minor
            if retry_after > 0:
                row = db.get(Cooldown, (event.owner, event.provider_id))
                until = utcnow() + timedelta(seconds=min(retry_after, 86400))
                if row:
                    row.until = max(row.until, until)
                else:
                    db.add(
                        Cooldown(
                            owner=event.owner,
                            provider_id=event.provider_id,
                            until=until,
                        )
                    )


def _fallback(store, owner, kind, pid):
    if pid == "default" and kind == "image":
        from .cloud import Cloud

        client = Cloud()
        if not client.images:
            raise ProviderError("默认模型已停用")
        return client
    with store.session() as db:
        if kind == "video":
            from .film_cloud import resolve

            return resolve(db, store, owner, pid)
        return resolve_provider(db, store, owner, pid)


def invoke(store, job, kind, provider_id, task, client, operation):
    """Execute a complete provider-specific request including its result validation."""
    primary = provider_id or "default"
    previous = revision = None
    deadline = time.monotonic() + 180
    for number in range(1, 5):
        reservation = _reserve(
            store, job, kind, primary, task, number, revision, previous
        )
        while not reservation:
            if time.monotonic() >= deadline:
                raise ProviderError("云端并发已满，等待超时，本次未发出请求")
            time.sleep(random.uniform(0.06, 0.18))
            reservation = _reserve(
                store, job, kind, primary, task, number, revision, previous
            )
        event, revision, retries, ids = reservation
        previous = event.provider_id
        try:
            selected = (
                client
                if previous == primary
                else _fallback(store, job.owner, kind, previous)
            )
        except (HTTPException, ProviderError, ValueError):
            _finish(store, event, "rejected", "备用模型不可用，未发送")
            raise ProviderError("请检查备用模型配置，已阻止外发") from None
        try:
            value = operation(selected)
        except SafeRetry as failure:
            _finish(store, event, "rejected", str(failure), failure.wait)
            if number > retries:
                raise ProviderError(str(failure)) from None
            wait = random.uniform(0.15, 0.35) * 2 ** (number - 1)
            if previous == ids[-1]:
                wait = max(wait, failure.wait)
            if wait > 5:
                raise ProviderError("模型限流等待过长，请稍后再试") from None
            time.sleep(wait)
            continue
        except Exception:
            _finish(store, event, "uncertain", "结果待核对，保留预估费用")
            raise
        _finish(store, event, "success", "生成成功")
        return value
    raise ProviderError("已达重试上限")


@router.get("/estimate")
def estimate(
    kind: Kind,
    provider_id: ProviderID,
    count: Annotated[int, Query(ge=1, le=50000)],
    db: Database,
    owner: Owner,
):
    return quote(db, owner, [(kind, provider_id, count)])


def check_revision(db, owner, request):
    # Older clients did not submit a quote. A submitted version is binding.
    revision = request.headers.get("X-Dispatch-Revision")
    if revision is not None and revision != str(lock_owner(db, owner).data["revision"]):
        raise HTTPException(409, "生产调度已变更，请重新确认模型和费用")
