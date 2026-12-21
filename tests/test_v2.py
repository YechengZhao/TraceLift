import json
import time
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.core import config
from app.db.session import SessionLocal
from app.main import app
from app.models.investigation import Run, Step
from app.services import planner
from app.services.agent import investigate as investigate_fn

PREFIX = "/api/v1"


def new_account():
    other = TestClient(app)
    creds = {"name": "u" + uuid4().hex[:9], "password": "testing_only"}
    assert other.post(PREFIX + "/auth/register", json=creds).status_code == 201
    return other, creds


def test_bearer_lifecycle_and_revocation(client):
    other, creds = new_account()
    assert other.post(PREFIX + "/auth/register", json=creds).status_code == 409
    assert (
        other.post(
            PREFIX + "/auth/login", json={**creds, "password": "wrong_123"}
        ).status_code
        == 401
    )
    cookie = other.cookies.get("tl_session")
    assert other.post(PREFIX + "/auth/logout", json={}).status_code == 200
    assert (
        other.get(PREFIX + "/runs", headers={"Cookie": "tl_session=" + cookie}).status_code
        == 401
    )
    assert other.post(PREFIX + "/auth/login", json=creds).status_code == 200
    assert other.get(PREFIX + "/auth/me").json() == {"name": creds["name"]}
    assert TestClient(app).get(PREFIX + "/runs").status_code == 401


def test_other_account_forbidden(client, investigate, sample):
    job = investigate(sample[0])
    other, _ = new_account()
    url = f"{PREFIX}/runs/{job['id']}"
    for path in ("", "/events", "/report"):
        assert other.get(url + path).status_code == 404
    assert other.post(url + "/review", json={"decision": "ack"}).status_code == 404
    assert job["id"] not in [x["id"] for x in other.get(PREFIX + "/runs").json()]


def test_dedup(client, sample):
    url = PREFIX + "/runs"
    header = {"Idempotency-Key": uuid4().hex}
    a = client.post(url, json=sample[1], headers=header)
    b = client.post(url, json=sample[1], headers=header)
    assert a.json()["id"] == b.json()["id"]
    assert client.post(url, json=sample[2], headers=header).status_code == 409
    assert client.get(url + "?status=invalid").status_code == 422


def test_events_and_deduplicated_worker(client, investigate, sample):
    job = investigate(sample[0])
    investigate_fn(job["id"])
    stream = client.get(f"{PREFIX}/runs/{job['id']}/events")
    assert stream.headers["content-type"].startswith("text/event-stream")
    event = json.loads(stream.text.split("data: ")[1])
    assert event["status"] == "done" and len(event["steps"]) == 7


def test_history_isolation_and_retrieval(client, investigate, sample):
    first = investigate(sample[0])
    assert (
        client.post(
            f"{PREFIX}/runs/{first['id']}/review",
            json={"decision": "ack", "comment": "private-comment"},
        ).status_code
        == 200
    )
    second = investigate(sample[0])
    refs = second["result"]["references"]
    assert any(r.get("id") == first["id"] for r in refs)
    assert "private-comment" not in str(refs)
    other, _ = new_account()
    rid = other.post(PREFIX + "/runs", json=sample[0]).json()["id"]
    refs = other.get(f"{PREFIX}/runs/{rid}").json()["result"]["references"]
    assert not any(r["kind"] == "history" for r in refs)


def test_usage_and_advice(monkeypatch, investigate, sample):
    monkeypatch.setattr(config, "READY", True)
    monkeypatch.setattr(config, "INPUT_PRICE", "2")
    monkeypatch.setattr(config, "OUTPUT_PRICE", "4")

    def model(options, obs, params, references, usage):
        usage["prompt_tokens"] += 10
        usage["completion_tokens"] += 5
        return options[0], "立即上线" if options[0] == "finish" else ""

    monkeypatch.setattr(planner, "choose", model)
    run = investigate(sample[0], mode="model")
    assert run["metrics"]["estimated_cny"] == pytest.approx(0.00032)
    assert run["metrics"]["blocked_advice"] and not run["result"]["advice"]
    assert run["result"]["level"] == "stop"


def test_budget(monkeypatch, investigate, sample):
    monkeypatch.setattr(config, "READY", True)
    monkeypatch.setattr(config, "MAX_CALLS", 1)
    monkeypatch.setattr(planner, "choose", lambda opts, *args: (opts[0], ""))
    run = investigate(sample[0], mode="model")
    assert run["metrics"]["calls"] == 1
    assert run["metrics"]["fallback"] and run["result"]["level"] == "stop"


def test_reclaim_stale_progress(monkeypatch, investigate, sample):
    from sqlalchemy import delete

    from app import worker

    job = investigate(sample[0])
    rid = job["id"]
    with SessionLocal() as db:
        row = db.get(Run, rid)
        row.status = "running"
        row.claim = "abandoned"
        row.result = None
        row.touched = int(time.time()) - 300
        db.execute(delete(Step).where(Step.run_id == rid, Step.number > 2))
        db.commit()
    sent = []
    monkeypatch.setattr(worker.process, "delay", sent.append)
    worker.repair.run()
    assert rid in sent
    investigate_fn(rid)
    with SessionLocal() as db:
        row = db.get(Run, rid)
        assert len(row.steps) == 7 and row.status == "done"
