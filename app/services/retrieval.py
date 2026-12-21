"""同账号知识检索。标签仅为一路召回信号，展示原始分数和证据位置。"""

import time

import numpy as np
from sqlalchemy import select

from app.db.session import SessionLocal
from app.models.investigation import Passage, Run
from app.services import embedding
from app.services.knowledge import LABELS, handbook_vectors, handbooks
from app.services.ranking import rank


def tags(obs):
    keys = []
    if obs["allocation"]["srm"]:
        keys.append("allocation")
    if obs["uplift"]["p"] is None or not obs["allocation"]["reliable"]:
        keys.append("sparse")
    if obs["segments"]["reversal"]:
        keys.append("reversal")
    if obs["segments"]["max_mix"] >= 2 - 1e-10:
        keys.append("mix")
    if obs.get("sensitivity", {}).get("flip"):
        keys.append("sensitive")
    return keys or ["general"]


def candidates(owner, before, vector):
    records = [dict(d) for d in handbooks()]
    if vector:
        for item, vec in zip(records, handbook_vectors(), strict=True):
            item["vector"] = vec
    with SessionLocal() as db:
        stmt = (
            select(Passage)
            .where(Passage.owner_id == owner)
            .order_by(Passage.id.desc())
            .limit(2000)
        )
        for p in db.scalars(stmt):
            records.append(
                dict(
                    key=f"D{p.digest[:16]}-{p.position}",
                    title=p.title,
                    location=p.location,
                    kind="document",
                    text=p.text,
                    tags=p.tags,
                    vector=np.frombuffer(p.vector, dtype="<f4")
                    if p.encoder == embedding.REV and vector
                    else None,
                )
            )
        stmt = (
            select(Run.id, Run.result, Run.review)
            .where(
                Run.owner_id == owner,
                Run.id < before,
                Run.status == "done",
                Run.review["decision"].as_string() == "ack",
            )
            .order_by(Run.id.desc())
            .limit(100)
        )
        history = []
        for rid, result, review in db.execute(stmt):
            lesson = review.get("lesson", "")
            text = result["heading"] + ("。复盘经验 · " + lesson if lesson else "")
            history.append(
                dict(
                    key=f"R{rid}",
                    id=rid,
                    title=f"已复核调查 AB-{rid:04d}",
                    location="人工确认",
                    kind="history",
                    tags=result.get("tags", []),
                    text=text,
                )
            )
    if vector and history:
        vecs = embedding.cached_history(owner, history)
        for row, vec in zip(history, vecs, strict=True):
            row["vector"] = vec
    return records + history


def search(
    owner, text, labels, *, before=2**31 - 1, mode="rerank", k=5, investigation=False
):
    start = time.monotonic()
    vector = mode in {"dense", "hybrid", "rerank"}
    qvec = None
    degraded = False
    try:
        if vector:
            qvec = embedding.embed([text], query=True)[0]
        rows = candidates(owner, before, vector)
    except Exception:
        if not vector:
            raise
        degraded = True
        rows = candidates(owner, before, False)
        qvec = None
    effective = "bm25" if mode == "dense" and degraded else mode
    ranked = rank(
        rows, text, labels, mode=effective, k=len(rows) if investigation else k, qvec=qvec
    )
    if investigation:
        # 历史和外部文档各保留配额，防止手册独占。标签无交集时只保留有内容匹配的资料。
        selected = []
        quotas = {"history": 2, "document": 2, "guide": 2}
        for item in ranked:
            s = item["scores"]
            overlap = bool(set(labels).intersection(item["tags"]))
            if not (overlap or s.get("bm25") or s.get("dense", 0) >= 0.6):
                continue
            if item["kind"] == "guide" and not overlap:
                continue
            if (
                item["kind"] == "history"
                and not overlap
                and not (s.get("dense", 0) >= 0.7 and s.get("bm25"))
            ):
                continue
            if quotas[item["kind"]] > 0:
                selected.append(item)
                quotas[item["kind"]] -= 1
        ranked = selected
    return dict(
        hits=ranked,
        mode=effective,
        encoder=embedding.REV if qvec is not None else None,
        degraded=degraded,
        candidates=len(rows),
        elapsed_ms=round(1000 * (time.monotonic() - start)),
    )


def retrieve(owner, run_id, obs, context="", extra=""):
    labels = tags(obs)
    text = " ".join([extra or context, *[LABELS[t] for t in labels]])
    return search(owner, text, labels, before=run_id, investigation=True)
