"""Private immutable files. Paths consist only of server-issued opaque IDs."""

import os
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import Depends, HTTPException, Request
from sqlalchemy import (
    JSON,
    ForeignKey,
    Index,
    String,
    UniqueConstraint,
    create_engine,
    event,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
    sessionmaker,
)

API = "/api/media/v1"


def new_id() -> str:
    return uuid4().hex


def utcnow() -> datetime:
    """Use naive UTC in both databases and add the UTC offset on serialization."""
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    pass


class Owned(Base):
    __abstract__ = True
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=new_id)
    owner: Mapped[str] = mapped_column(String(128), index=True)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Asset(Owned):
    __tablename__ = "media_assets"
    name: Mapped[str]
    mime: Mapped[str]
    width: Mapped[int]
    height: Mapped[int]
    deleted: Mapped[bool] = mapped_column(default=False)

    def public(self):
        return {
            "id": self.id,
            "name": self.name,
            "width": self.width,
            "height": self.height,
            "created_at": self.created_at.replace(tzinfo=UTC),
            "url": f"{API}/assets/{self.id}/file",
        }


class Preset(Owned):
    __tablename__ = "media_presets"
    library: Mapped[str]
    name: Mapped[str]
    config: Mapped[dict] = mapped_column(JSON)


class Favorite(Base):
    __tablename__ = "media_favorites"
    owner: Mapped[str] = mapped_column(String(128), primary_key=True)
    preset_id: Mapped[str] = mapped_column(String(32), primary_key=True)


class Job(Owned):
    __tablename__ = "media_jobs"
    __table_args__ = (
        UniqueConstraint("owner", "key"),
        Index("ix_media_jobs_ready", "status", "available_at"),
        Index("ix_media_jobs_history", "owner", "created_at"),
    )
    key: Mapped[str] = mapped_column(String(128))
    status: Mapped[str] = mapped_column(default="queued")
    config: Mapped[dict] = mapped_column(JSON)
    description: Mapped[str]
    total: Mapped[int]
    error: Mapped[str | None]
    available_at: Mapped[datetime] = mapped_column(default=utcnow)
    fence: Mapped[str | None]
    outputs: Mapped[list["Output"]] = relationship(order_by="Output.position")

    def public(self):
        return {
            "id": self.id,
            "status": self.status,
            "created_at": self.created_at.replace(tzinfo=UTC),
            "config": self.config,
            "total": self.total,
            "error": self.error,
            "outputs": [file.public() for file in self.outputs],
        }


class Output(Base):
    __tablename__ = "media_outputs"
    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    job_id: Mapped[str] = mapped_column(ForeignKey(Job.id), index=True)
    position: Mapped[int]
    width: Mapped[int]
    height: Mapped[int]
    kind: Mapped[str]
    module: Mapped[str | None]

    def public(self):
        return {
            "id": self.id,
            "kind": self.kind,
            "width": self.width,
            "height": self.height,
            "url": f"{API}/outputs/{self.id}/file",
            "module": self.module,
        }


class Plan(Owned):
    __tablename__ = "media_plans"
    snapshot: Mapped[dict] = mapped_column(JSON)
    digest: Mapped[str]


class Store:
    def __init__(self):
        default = Path(__file__).resolve().parents[1] / "data"
        self.root = Path(os.getenv("MEDIA_DATA_DIR") or default).resolve()
        url = os.getenv("MEDIA_DATABASE_URL") or f"sqlite:///{self.root / 'studio.db'}"
        if url.startswith("postgresql://"):
            url = url.replace("postgresql://", "postgresql+psycopg://", 1)
        self.engine = create_engine(url, pool_pre_ping=True, hide_parameters=True)
        if self.engine.dialect.name == "sqlite":
            event.listen(self.engine, "connect", self._configure_sqlite)
        self.session = sessionmaker(self.engine, expire_on_commit=False)

    @staticmethod
    def _configure_sqlite(db, record):
        db.execute("PRAGMA busy_timeout=15000")
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA journal_mode=WAL")

    def initialize(self):
        self.root.mkdir(parents=True, exist_ok=True)
        Base.metadata.create_all(self.engine)

    def path(self, file_id: str) -> Path:
        if not re.fullmatch("[a-f0-9]{32}", file_id):
            raise HTTPException(404, "文件不存在")
        return self.root / file_id

    def existing(self, file_id: str) -> Path:
        path = self.path(file_id)
        if not path.is_file() or path.is_symlink():
            raise HTTPException(404, "文件不存在或已移走")
        return path


def get_store(request: Request) -> Store:
    return request.app.state.store


Storage = Annotated[Store, Depends(get_store)]


def get_session(store: Storage):
    with store.session() as session:
        yield session


Database = Annotated[Session, Depends(get_session)]


def owned(db: Session, model, owner: str, object_id: str):
    item = db.query(model).filter_by(owner=owner, id=object_id).one_or_none()
    if item is None:
        raise HTTPException(404, "记录不存在")
    return item
