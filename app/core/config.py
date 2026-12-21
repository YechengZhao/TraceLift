"""读取服务端配置。密钥永远不进入数据库或前端。"""

import math
import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from sqlalchemy import URL

ROOT = Path(__file__).resolve().parents[2]
DATA = Path(os.getenv("TRACELIFT_DATA", ROOT / "data")).resolve()
DB_URL = "sqlite:///" + (DATA / "tracelift-v3.db").as_posix()
MODEL = os.getenv("TL_MODEL", "").strip()
KEY = os.getenv("TL_API_KEY", "").strip()
BASE = os.getenv("TL_BASE_URL", "").rstrip("/")
url = urlsplit(BASE)
LOCAL = url.hostname in {"localhost", "127.0.0.1", "::1"}
READY = bool(
    MODEL
    and url.hostname
    and not (url.username or url.password or url.query or url.fragment)
    and ((url.scheme == "https" and KEY) or (LOCAL and url.scheme in {"http", "https"}))
)


if os.getenv("TL_MYSQL_HOST"):
    DB_URL = URL.create(
        "mysql+pymysql",
        username=os.getenv("TL_MYSQL_USER", "tracelift"),
        password=os.environ["TL_MYSQL_PASSWORD"],
        host=os.environ["TL_MYSQL_HOST"],
        port=int(os.getenv("TL_MYSQL_PORT", "3306")),
        database=os.getenv("TL_MYSQL_DB", "tracelift"),
        query={"charset": "utf8mb4"},
    )
BROKER = os.getenv("TL_REDIS_URL", "")
JWT_SECRET = os.getenv("TL_JWT_SECRET") or secrets.token_urlsafe(48)
if len(JWT_SECRET.encode()) < 32:
    raise RuntimeError("TL_JWT_SECRET 至少 32 字节")
SECURE = os.getenv("TL_SECURE_COOKIE") == "1"
INPUT_PRICE = os.getenv("TL_IN_PER_MILLION")
OUTPUT_PRICE = os.getenv("TL_OUT_PER_MILLION")
MAX_CALLS = int(os.getenv("TL_MAX_CALLS", "9"))
if not 1 <= MAX_CALLS <= 10:
    raise RuntimeError("TL_MAX_CALLS 必须在 1 到 10 之间")
MODE_TIMEOUT = int(os.getenv("TL_TIMEOUT", "30"))
if not 1 <= MODE_TIMEOUT <= 60:
    raise RuntimeError("TL_TIMEOUT 必须在 1 到 60 之间")

for price in (INPUT_PRICE, OUTPUT_PRICE):
    if price and not (math.isfinite(float(price)) and 0 <= float(price) <= 1e9):
        raise ValueError("请设置有效的每百万 Token 人民币单价")
