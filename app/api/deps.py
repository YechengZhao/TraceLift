from datetime import UTC, datetime, timedelta

import jwt
from fastapi import HTTPException, Request, Response

from app.core import config
from app.db.session import SessionLocal
from app.models.investigation import User


def get_db():
    with SessionLocal() as db:
        yield db


def login_cookie(response: Response, user: User):
    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": str(user.id),
            "rev": user.revision,
            "iat": now,
            "exp": now + timedelta(hours=8),
            "aud": "tracelift",
        },
        config.JWT_SECRET,
        algorithm="HS256",
    )
    response.set_cookie(
        "tl_session",
        token,
        httponly=True,
        samesite="strict",
        secure=config.SECURE,
        max_age=28800,
        path="/api",
    )


def current_user(request: Request) -> User:
    try:
        payload = jwt.decode(
            request.cookies.get("tl_session", ""),
            config.JWT_SECRET,
            algorithms=["HS256"],
            audience="tracelift",
            options={"require": ["sub", "rev", "iat", "exp"]},
        )
        with SessionLocal() as db:
            user = db.get(User, int(payload["sub"]))
            if user and user.revision == payload["rev"]:
                return user
    except (jwt.InvalidTokenError, ValueError, TypeError):
        pass
    raise HTTPException(401, "请先登录或重新登录")
