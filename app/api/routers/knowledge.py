from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, func, select

from app.api.deps import current_user
from app.db.session import SessionLocal
from app.models.investigation import Passage, User
from app.services.knowledge import LABELS, handbooks, ingest
from app.services.retrieval import search

router = APIRouter(prefix="/knowledge")
Tag = Literal["mix", "allocation", "reversal", "sparse", "sensitive", "general"]


class Doc(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    filename: str = Field(min_length=1, max_length=100, pattern=r"^[^/\\\x00-\x1f]+$")
    tags: list[Tag] = Field(default_factory=list, max_length=6)
    payload: str = Field(min_length=1, max_length=2800000)


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    text: str = Field(min_length=1, max_length=300)
    labels: list[Tag] = Field(default_factory=list, max_length=6)
    mode: Literal["hybrid", "tags", "dense", "bm25", "rerank"] = "rerank"
    k: int = Field(default=5, ge=1, le=10)


@router.get("")
def library(user: User = Depends(current_user)):
    with SessionLocal() as db:
        stmt = (
            select(
                Passage.digest,
                Passage.title,
                func.count().label("chunks"),
                func.max(Passage.created).label("created"),
            )
            .where(Passage.owner_id == user.id)
            .group_by(Passage.digest, Passage.title)
            .order_by(func.max(Passage.id).desc())
        )
        return dict(
            labels=LABELS,
            handbook=handbooks(),
            files=[dict(r) for r in db.execute(stmt).mappings()],
        )


@router.post("", status_code=201)
def add(form: Doc, user: User = Depends(current_user)):
    return ingest(user.id, form)


@router.post("/search")
def lookup(form: Query, user: User = Depends(current_user)):
    return search(user.id, **form.model_dump())


@router.post("/{digest}/remove")
def remove(digest: str, user: User = Depends(current_user)):
    with SessionLocal() as db:
        n = db.execute(
            delete(Passage).where(Passage.owner_id == user.id, Passage.digest == digest)
        ).rowcount
        if not n:
            raise HTTPException(404, "未找到文档")
        db.commit()
        return {"removed": n}
