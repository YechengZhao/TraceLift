from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import update
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.routers.auth import router as auth
from app.api.routers.investigations import router
from app.api.routers.knowledge import router as knowledge
from app.core.config import BROKER, DATA, ROOT
from app.db.session import Base, SessionLocal, engine
from app.models.investigation import Run


@asynccontextmanager
async def lifespan(app: FastAPI):
    DATA.mkdir(exist_ok=True, parents=True)
    Base.metadata.create_all(engine)
    if not BROKER:
        with SessionLocal() as db:
            db.execute(
                update(Run)
                .where(Run.status.in_(["running", "queued"]))
                .values(status="failed", claim=None, note="上次运行中断，请重新发起。")
            )
            db.commit()
    yield
    engine.dispose()


app = FastAPI(title="TraceLift 实验调查", version="3.0", lifespan=lifespan)
app.add_middleware(
    TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"]
)


@app.exception_handler(RequestValidationError)
async def invalid(request: Request, exc: RequestValidationError):
    first = exc.errors()[0]
    return JSONResponse(
        status_code=422,
        content={
            "detail": str(first["loc"][-1])
            + " · "
            + first["msg"].removeprefix("Value error, ")
        },
    )


@app.middleware("http")
async def browser_guard(req: Request, call_next):
    if req.method == "POST":
        if req.headers.get("content-type", "").split(";")[0] != "application/json":
            return JSONResponse({"detail": "请提交 JSON"}, 415)
        if req.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse({"detail": "不接受跨站提交"}, 403)
    response = await call_next(req)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    if req.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


app.include_router(auth, prefix="/api/v1", tags=["账号"])
app.include_router(router, prefix="/api/v1", tags=["调查"])
app.include_router(knowledge, prefix="/api/v1", tags=["知识库"])
app.mount("/", StaticFiles(directory=ROOT / "app" / "static", html=True), name="web")
