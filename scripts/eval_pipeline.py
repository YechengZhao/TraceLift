"""实际 SQL 检索与配额实验。使用隔离库，不覆盖任何已有调查。"""

import csv
import json
import os
import sys
import tempfile
from pathlib import Path


def main():
    root = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(root))
    with tempfile.TemporaryDirectory() as work:
        for name in list(os.environ):
            if name.startswith("TL_"):
                os.environ.pop(name)
        os.environ["TRACELIFT_DATA"] = work
        from app.db.session import Base, SessionLocal, engine
        from app.models.investigation import Run, User
        from app.services.knowledge import LABELS
        from app.services.ranking import MODES
        from app.services.retrieval import search

        with (root / "evaluation/cases.tsv").open(encoding="utf8") as f:
            cases = list(csv.DictReader(f, delimiter="\t"))
        Base.metadata.create_all(engine)
        trials = []
        with SessionLocal() as db:
            u = User(name="fixture", password_hash="disabled")
            db.add(u)
            db.flush()
            uid = u.id
            for c in cases:
                labels = c["tags"].split()
                db.add(
                    Run(
                        id=int(c["id"]),
                        owner_id=uid,
                        title="复核",
                        status="done",
                        params={},
                        review=dict(decision="ack", lesson=c["lesson"]),
                        result=dict(heading=LABELS[labels[0]], tags=labels),
                    )
                )
            db.commit()
        try:
            for c in cases:
                labels = c["tags"].split()
                for q in ("query_a", "query_b"):
                    query = c[q] + " " + " ".join(LABELS[t] for t in labels)
                    trial = dict(target="R" + c["id"], query=query, output={})
                    for mode in MODES:
                        result = search(uid, query, labels, mode=mode, investigation=True)
                        assert (
                            not result["degraded"]
                            and result["candidates"] == len(cases) + 16
                        )
                        hits = [r["key"] for r in result["hits"] if r["kind"] == "history"]
                        assert len(hits) <= 2
                        trial["output"][mode] = hits
                    trials.append(trial)
        finally:
            engine.dispose()
        summary = {
            mode: sum(t["target"] in t["output"][mode] for t in trials) for mode in MODES
        }
        print(
            json.dumps(
                dict(queries=len(trials), quota=2, hit_counts=summary, trials=trials),
                ensure_ascii=False,
                indent=2,
            )
        )


if __name__ == "__main__":
    main()
