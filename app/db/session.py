from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from app.core.config import DB_URL


class Base(DeclarativeBase):
    pass


if isinstance(DB_URL, str):
    engine = create_engine(DB_URL, connect_args={"check_same_thread": False, "timeout": 25})

    @event.listens_for(engine, "connect")
    def configure(connection, record):
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA journal_mode=WAL")
else:
    engine = create_engine(
        DB_URL,
        pool_pre_ping=True,
        pool_recycle=1200,
        isolation_level="READ COMMITTED",
        connect_args={"connect_timeout": 5},
    )
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
