import asyncio
import json

from fastapi import APIRouter, BackgroundTasks, Depends, Header, HTTPException, Query
from fastapi.responses import Response, StreamingResponse
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.deps import current_user, get_db
from app.core import config
from app.db.session import SessionLocal
from app.models.investigation import Run, User
from app.schemas.investigation import NewRun, Review, parse_rows
from app.services import runs
from app.services.agent import investigate

router = APIRouter()
EXAMPLES = {
    "checkout": "结算页一键支付改版",
    "search": "搜索结果排序优化",
    "banner": "首页横幅样式调整",
    "low": "新客引导文案测试",
}


def samples():
    return [
        dict(
            title=title,
            csv_text=(config.ROOT / "examples" / (name + ".csv")).read_text("utf-8"),
        )
        for name, title in EXAMPLES.items()
    ]


@router.get("/config")
def options():
    return {
        "model_ready": config.READY,
        "examples": samples(),
        "queue": bool(config.BROKER),
        "storage": "SQLite" if isinstance(config.DB_URL, str) else "MySQL",
    }


@router.get("/runs")
def history(
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
    offset: int = Query(0, ge=0),
    status: str | None = Query(None, pattern="^(queued|running|done|failed)$"),
):
    stmt = select(Run).where(Run.owner_id == user.id)
    if status:
        stmt = stmt.where(Run.status == status)
    return [
        runs.brief(row)
        for row in db.scalars(stmt.order_by(Run.id.desc()).offset(offset).limit(50))
    ]


@router.post("/runs", status_code=202)
def start(
    form: NewRun,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
    key: str | None = Header(None, alias="Idempotency-Key", pattern=r"^[a-z0-9_-]{1,64}$"),
):
    if form.mode != "local" and not config.READY:
        raise HTTPException(409, "请先在服务端配置模型")
    try:
        row = runs.create(db, form, user.id, key)
    except IntegrityError:
        db.rollback()
        if not key:
            raise
        row = db.scalar(select(Run).where(Run.owner_id == user.id, Run.request_id == key))
        params = form.model_dump(exclude={"title", "csv_text"})
        params["rows"] = parse_rows(form.csv_text)
        if not row or row.params != params or row.title != form.title:
            raise HTTPException(409, "同一请求编号对应的数据不一致") from None
        return runs.brief(row)
    if config.BROKER:
        from app.worker import process

        try:
            process.delay(row.id)
        except Exception:
            # 记录已经提交，Beat 将重新投递。不能再启动本地副本。
            return {**runs.brief(row), "dispatch": "pending"}
    else:
        background.add_task(investigate, row.id)
    return runs.brief(row)


@router.get("/runs/{run_id}")
def detail(run_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)):
    return runs.describe(runs.find(db, run_id, user.id))


@router.get("/runs/{run_id}/events")
def events(run_id: int, user: User = Depends(current_user)):
    with SessionLocal() as db:
        runs.find(db, run_id, user.id)

    def snapshot():
        with SessionLocal() as db:
            if db.scalar(select(User.revision).where(User.id == user.id)) != user.revision:
                return None
            return runs.describe(runs.find(db, run_id, user.id))

    async def stream():
        previous = None
        for i in range(240):
            data = await run_in_threadpool(snapshot)
            if data is None:
                return
            cursor = (data["status"], len(data["steps"]))
            if previous != cursor:
                payload = json.dumps(data, ensure_ascii=False)
                yield f"event: progress\ndata: {payload}\n\n"
                previous = cursor
            elif i % 24 == 0:
                yield ": ping\n\n"
            if cursor[0] in {"done", "failed"}:
                return
            await asyncio.sleep(0.45)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/runs/{run_id}/review")
def submit_review(
    run_id: int,
    form: Review,
    db: Session = Depends(get_db),
    user: User = Depends(current_user),
):
    return runs.review(db, run_id, form, user.id)


@router.get("/runs/{run_id}/report")
def download(
    run_id: int, db: Session = Depends(get_db), user: User = Depends(current_user)
):
    row = runs.find(db, run_id, user.id)
    if row.status != "done":
        raise HTTPException(409, "调查尚未完成")
    return Response(
        runs.report(row),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="TraceLift-{run_id}.md"'},
    )
