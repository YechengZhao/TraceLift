from datetime import UTC, datetime

from sqlalchemy import JSON, ForeignKey, Index, LargeBinary, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


def timestamp() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(35), unique=True)
    password_hash: Mapped[str] = mapped_column(String(256))
    revision: Mapped[int] = mapped_column(default=1)


class Run(Base):
    __tablename__ = "runs"
    __table_args__ = (
        Index("ix_runs_owner_id", "owner_id", "id"),
        Index("ix_runs_status_touch", "status", "touched"),
        UniqueConstraint("owner_id", "request_id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    request_id: Mapped[str | None] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(64))
    created: Mapped[str] = mapped_column(String(40), default=timestamp)
    status: Mapped[str] = mapped_column(String(16), default="queued")
    claim: Mapped[str | None] = mapped_column(String(32))
    touched: Mapped[int] = mapped_column(default=0)
    params: Mapped[dict] = mapped_column(JSON)
    metrics: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    review: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    note: Mapped[str] = mapped_column(Text, default="")
    steps: Mapped[list["Step"]] = relationship(order_by="Step.number")


class Step(Base):
    __tablename__ = "steps"
    __table_args__ = (
        UniqueConstraint("run_id", "number"),
        UniqueConstraint("run_id", "tool"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("runs.id"))
    number: Mapped[int]
    tool: Mapped[str] = mapped_column(String(35))
    source: Mapped[str] = mapped_column(String(12))
    summary: Mapped[str] = mapped_column(Text)
    evidence: Mapped[dict] = mapped_column(JSON)
    elapsed_ms: Mapped[int]


class Passage(Base):
    """一个账号内相同正文只建一次索引，历史报告保留当时的引用快照。"""

    __tablename__ = "kb_passages"
    __table_args__ = (
        UniqueConstraint("owner_id", "digest", "position"),
        Index("ix_passage_owner", "owner_id", "id"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    digest: Mapped[str] = mapped_column(String(64))
    position: Mapped[int]
    title: Mapped[str] = mapped_column(String(100))
    location: Mapped[str] = mapped_column(String(128))
    text: Mapped[str] = mapped_column(Text)
    tags: Mapped[list] = mapped_column(JSON)
    encoder: Mapped[str] = mapped_column(String(50))
    vector: Mapped[bytes] = mapped_column(LargeBinary(2048))
    created: Mapped[str] = mapped_column(String(40), default=timestamp)
