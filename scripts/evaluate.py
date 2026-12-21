"""合成场景回放。直接运行应用图，临时 SQLite，不访问已有任务。"""

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path


def main(mode):
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    temp = tempfile.TemporaryDirectory()
    os.environ["TRACELIFT_DATA"] = temp.name
    for k in ("TL_MYSQL_HOST", "TL_REDIS_URL"):
        os.environ.pop(k, None)
    from app.api.routers.investigations import samples
    from app.core import config
    from app.db.session import Base, SessionLocal, engine
    from app.main import app  # noqa: F401
    from app.models.investigation import Run, User
    from app.schemas.investigation import NewRun
    from app.services import runs
    from app.services.agent import investigate

    if mode != "local" and not config.READY:
        raise SystemExit("未配置模型服务")
    Base.metadata.create_all(engine)
    results = []
    with SessionLocal() as db:
        user = User(name="evaluation", password_hash="disabled")
        db.add(user)
        db.commit()
        inputs = samples()
        for i, expected in enumerate(["stop", "pass", "stop", "wait", "wait", "pass"]):
            index = i if i < 4 else 1
            form = NewRun(
                **inputs[index],
                mode=mode,
                threshold=5 if i == 4 else 0.5,
                focus="robust" if i == 5 else "launch",
            )
            rid = runs.create(db, form, user.id).id
            investigate(rid)
            db.expire_all()
            run = db.get(Run, rid)
            metrics = run.metrics
            actual = (run.result or {}).get("level")
            names = [s.tool for s in run.steps]
            base = [7, 3, 4, 3, 3, 6][i]
            results.append(
                dict(
                    case=i + 1,
                    expected=expected,
                    actual=actual,
                    correct=expected == actual,
                    steps=names,
                    additional=len(names) - base,
                    retrieval=(run.result or {}).get("retrieval"),
                    citations=[r["key"] for r in (run.result or {}).get("references", [])],
                    advice=(run.result or {}).get("advice"),
                    **metrics,
                )
            )
    engine.dispose()
    temp.cleanup()
    print(
        json.dumps(
            dict(
                mode=mode,
                total=len(results),
                matched=sum(r["correct"] for r in results),
                fallbacks=sum(bool(r.get("fallback")) for r in results),
                extra_tools=sum(r["additional"] for r in results),
                model_calls=sum(r.get("calls", 0) for r in results),
                blocked_advice=sum(bool(r.get("blocked_advice")) for r in results),
                input_tokens=sum(r["prompt_tokens"] for r in results),
                output_tokens=sum(r["completion_tokens"] for r in results),
                referenced_proposals=sum(bool(r.get("proposal")) for r in results),
                ambiguous=sum(bool(r.get("quality_reason")) for r in results),
                cases=results,
            ),
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=["local", "model", "assist"], default="local")
    main(parser.parse_args().mode)
