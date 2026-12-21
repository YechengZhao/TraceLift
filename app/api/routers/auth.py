from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field, SecretStr
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import current_user, get_db, login_cookie
from app.api.routers.investigations import samples
from app.models.investigation import User
from app.schemas.investigation import NewRun
from app.services import runs
from app.services.agent import investigate

router = APIRouter(prefix="/auth")
hasher = PasswordHasher(time_cost=2, memory_cost=32768, parallelism=2)
dummy = hasher.hash("timing-only")


class Credentials(BaseModel):
    name: str = Field(min_length=3, max_length=32, pattern=r"^[a-zA-Z0-9_]{3,32}$")
    password: SecretStr = Field(min_length=8, max_length=128)


@router.post("/register", status_code=201)
def register(form: Credentials, response: Response, db: Session = Depends(get_db)):
    user = User(
        name=form.name.lower(), password_hash=hasher.hash(form.password.get_secret_value())
    )
    db.add(user)
    try:
        db.flush()
        # 创建账号时只运行内置合成本地示例，不接触外部模型。
        seed = runs.create(db, NewRun(**samples()[0]), user.id)
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "用户名已存在") from None
    db.close()
    investigate(seed.id)
    login_cookie(response, user)
    return {"name": user.name}


@router.post("/login")
def login(form: Credentials, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.name == form.name.lower()))
    try:
        valid = hasher.verify(
            user.password_hash if user else dummy, form.password.get_secret_value()
        )
    except VerificationError:
        valid = False
    if not user or not valid:
        raise HTTPException(401, "用户名或密码错误")
    login_cookie(response, user)
    return {"name": user.name}


@router.get("/me")
def profile(user: User = Depends(current_user)):
    return {"name": user.name}


@router.post("/logout")
def logout(
    response: Response, user: User = Depends(current_user), db: Session = Depends(get_db)
):
    db.execute(update(User).where(User.id == user.id).values(revision=User.revision + 1))
    db.commit()
    response.delete_cookie("tl_session", path="/api")
    return {"ok": True}
