"""文件只在导入请求内处理。仅保存切块和向量，不保存原始上传。"""

import base64
import hashlib
import io
import re
from functools import lru_cache
from pathlib import Path

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.db.session import SessionLocal
from app.models.investigation import Passage
from app.services.embedding import REV, embed

HANDBOOK = Path(__file__).resolve().parents[1] / "knowledge" / "handbook.md"
LABELS = dict(
    allocation="实验分流异常",
    reversal="辛普森反转",
    mix="人群结构偏移",
    sparse="有效计数不足",
    sensitive="结果依赖特定人群",
    general="上线护栏评审",
)


@lru_cache(maxsize=1)
def handbooks():
    text = HANDBOOK.read_text("utf8")
    docs = []
    for chunk in text.split("\n## ")[1:]:
        head, body = chunk.strip().split("\n", 1)
        uid, labels, title = head.split(" | ")
        docs.append(
            dict(
                key=uid,
                title=title,
                tags=labels.split(),
                text=body.strip(),
                kind="guide",
                location="实验排查手册 · " + uid,
            )
        )
    return docs


@lru_cache(maxsize=1)
def handbook_vectors():
    return embed([r["title"] + " " + r["text"] for r in handbooks()])


def blocks(file_name, payload):
    """每块不跨页或标题。长段用 320 字符窗口，保留 48 字符重叠。"""
    if len(payload) > 2_800_000:
        raise ValueError("文件超过 2 MB")
    raw = base64.b64decode(payload, validate=True)
    if len(raw) > 2_000_000:
        raise ValueError("文件超过 2 MB")
    digest = hashlib.sha256(raw).hexdigest()
    ext = Path(file_name).suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader

        try:
            pdf = PdfReader(io.BytesIO(raw))
            if pdf.is_encrypted or len(pdf.pages) > 30:
                raise ValueError
            pages = [
                (f"第 {idx} 页", page.extract_text() or "")
                for idx, page in enumerate(pdf.pages, 1)
            ]
        except Exception:
            raise ValueError("请使用未加密、可复制文字且不超过 30 页的 PDF") from None
    elif ext in {".txt", ".md"}:
        pages = [("正文", raw.decode("utf-8-sig"))]
    else:
        raise ValueError("只接受 .txt、.md、.pdf")
    if sum(len(t) for _, t in pages) > 30000:
        raise ValueError("请将正文拆成不超过 3 万字的文件")
    result = []
    for page, text in pages:
        heading = page
        for section in re.split(r"(?m)(?=^#{1,6}\s+)", text):
            if section.startswith("#"):
                head, _, section = section.partition("\n")
                heading = (page + " · " + head.lstrip("# "))[:96]
            section = " ".join(section.replace("\x00", "").split())
            for offset in range(0, len(section), 272):
                result.append(
                    (f"{heading} · 片段 {len(result) + 1}", section[offset : offset + 320])
                )
                if offset + 320 >= len(section):
                    break
    if not result or len(result) > 128:
        raise ValueError("未提取到正文或片段超过 128 个，请检查文件。扫描件请先做 OCR")
    return digest, result


def ingest(owner, form):
    try:
        digest, items = blocks(form.filename, form.payload)
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(
            422, "请检查文件格式和编码" if isinstance(exc, UnicodeError) else str(exc)
        ) from None
    with SessionLocal() as db:
        if db.scalar(
            select(Passage.id).where(Passage.owner_id == owner, Passage.digest == digest)
        ):
            raise HTTPException(409, "此内容已导入，修改标签请先移除原文件")
    try:
        vectors = embed([f"{form.filename} {loc} {body}" for loc, body in items])
    except Exception:
        raise HTTPException(
            503, "向量模型不可用，文件未写入。请检查离线依赖和模型文件"
        ) from None
    with SessionLocal() as db:
        for pos, ((loc, body), vec) in enumerate(zip(items, vectors, strict=True), 1):
            db.add(
                Passage(
                    owner_id=owner,
                    digest=digest,
                    title=form.filename,
                    location=loc,
                    position=pos,
                    text=body,
                    tags=form.tags,
                    encoder=REV,
                    vector=vec.tobytes(),
                )
            )
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(409, "重复文件，未新增片段") from None
    return dict(digest=digest, chunks=len(items), encoder=REV)
