"""不依赖网络的异常注入：校验拒绝非法模型响应、租约过期和重复投递。"""

import json
import os
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import httpx


def main():
    with tempfile.TemporaryDirectory() as temp:
        for key in list(os.environ):
            if key.startswith("TL_"):
                os.environ.pop(key)
        os.environ["TRACELIFT_DATA"] = temp
        from sqlalchemy import delete

        from app import worker
        from app.api.routers.investigations import samples
        from app.db.session import Base, SessionLocal, engine
        from app.main import app  # noqa: F401
        from app.models.investigation import Run, Step, User
        from app.schemas.investigation import NewRun
        from app.services import agent, planner, runs

        Base.metadata.create_all(engine)
        with SessionLocal() as db:
            u = User(name="recovery", password_hash="disabled")
            db.add(u)
            db.commit()
            rows = []
            for i in range(30):
                row = runs.create(db, NewRun(**samples()[0], mode="model"), u.id)
                fault = (
                    "timeout",
                    "unknown_tool",
                    "early_finish",
                    "bad_args",
                    "bad_citation",
                )[i % 5]

                def inject(url, fault=fault, **kw):
                    if fault == "timeout":
                        raise httpx.ReadTimeout("test")
                    options = [f["function"]["name"] for f in kw["json"]["tools"]]
                    choice = dict(
                        unknown_tool="bad",
                        early_finish="finish",
                        bad_args="allocation",
                        bad_citation=options[0],
                    )[fault]
                    args = {"bogus": 1} if fault == "bad_args" else {}
                    if choice == "finish":
                        args = dict(
                            tool="uplift",
                            ref="unknown",
                            check="检查日志",
                            hypothesis="漏报",
                            against="日志完整",
                        )
                    return httpx.Response(
                        200,
                        request=httpx.Request("POST", "http://localhost"),
                        json={
                            "choices": [
                                {
                                    "message": {
                                        "tool_calls": [
                                            {
                                                "function": {
                                                    "name": choice,
                                                    "arguments": json.dumps(args),
                                                }
                                            }
                                        ]
                                    }
                                }
                            ],
                            "usage": {"completion_tokens": 1, "prompt_tokens": 1},
                        },
                    )

                with patch.object(planner.httpx, "post", side_effect=inject):
                    agent.investigate(row.id)
                db.refresh(row)
                ok = (
                    row.status == "done"
                    and row.metrics["fallback"]
                    and row.result["level"] == "stop"
                    and not row.result["advice"]
                )
                rows.append(
                    dict(id=row.id, kind=fault, passed=ok, reason=row.metrics.get("reason"))
                )
            recovered = []
            for i in range(18):
                row = db.get(Run, rows[i]["id"])
                keep = 1 + i % 6
                step_ids = [s.id for s in row.steps[:keep]]
                db.execute(delete(Step).where(Step.run_id == row.id, Step.number > keep))
                row.claim = "expired"
                row.status = "running"
                row.result = None
                row.metrics = {}
                row.params = {**row.params, "mode": "local"}
                row.touched = int(time.time()) - 400
                db.commit()
                sent = []
                with patch.object(worker.process, "delay", side_effect=sent.append):
                    worker.repair.run()
                assert row.id in sent
                with ThreadPoolExecutor(max_workers=4) as pool:
                    list(pool.map(agent.investigate, [row.id] * 4))
                db.expire_all()
                names = [s.tool for s in row.steps]
                ok = (
                    row.status == "done"
                    and row.result["level"] == "stop"
                    and len(set(names)) == len(names) == 7
                    and step_ids == [s.id for s in row.steps[:keep]]
                )
                recovered.append(dict(id=row.id, kept=keep, passed=ok, tools=names))
        engine.dispose()
        print(
            json.dumps(
                dict(
                    model_faults_passed=sum(x["passed"] for x in rows),
                    faults=len(rows),
                    recoveries_passed=sum(x["passed"] for x in recovered),
                    recoveries=len(recovered),
                    competing_workers=4,
                    fault_trials=rows,
                    recovery_trials=recovered,
                ),
                indent=2,
            )
        )
        assert all(x["passed"] for x in rows + recovered)


if __name__ == "__main__":
    main()
