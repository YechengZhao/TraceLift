"""Celery 只传递调查编号。延迟确认与定期巡检负责恢复中断任务。"""

import time

from celery import Celery
from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError

from app.core.config import BROKER
from app.db.session import SessionLocal
from app.models.investigation import Run
from app.services.agent import LEASE, investigate

celery = Celery("tracelift", broker=BROKER or "memory://")
celery.conf.update(
    task_ignore_result=True,
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    task_serializer="json",
    accept_content=["json"],
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    task_publish_retry=False,
    broker_transport_options={
        "visibility_timeout": 900,
        "socket_connect_timeout": 2,
        "socket_timeout": 3,
        "max_retries": 1,
    },
    beat_schedule={"repair": {"task": "tracelift.repair", "schedule": 45.0}},
)


@celery.task(name="tracelift.process", bind=True, max_retries=3)
def process(self, rid):
    try:
        investigate(rid, retry=self.request.retries < 3)
    except OperationalError as exc:
        raise self.retry(exc=exc, countdown=2**self.request.retries) from exc


@celery.task(name="tracelift.repair")
def repair():
    now = int(time.time())
    with SessionLocal() as db:
        db.execute(
            update(Run)
            .where(Run.status == "running", Run.touched < now - LEASE)
            .values(status="queued", claim=None, touched=0)
        )
        ids = list(
            db.scalars(
                select(Run.id)
                .where(Run.status == "queued", Run.touched < now - 60)
                .order_by(Run.touched)
                .limit(100)
            )
        )
        if ids:
            db.execute(
                update(Run)
                .where(Run.id.in_(ids), Run.status == "queued")
                .values(touched=now)
            )
        db.commit()
    for rid in ids:
        process.delay(rid)
