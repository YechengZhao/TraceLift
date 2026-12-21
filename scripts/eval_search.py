"""固定的单相关答案合成对照。运行前不要求启动 API。"""

import csv
import json
import math
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services.embedding import REV, embed
from app.services.knowledge import LABELS
from app.services.ranking import MODES, rank

root = Path(__file__).resolve().parents[1]


def main():
    with (root / "evaluation/cases.tsv").open(encoding="utf8") as f:
        cases = list(csv.DictReader(f, delimiter="\t"))
    records = []
    for c in reversed(cases):
        labels = c["tags"].split()
        records.append(
            dict(
                key=c["id"],
                tags=labels,
                title="已复核调查 AB-" + c["id"],
                text=LABELS[labels[0]] + "。复盘经验 · " + c["lesson"],
            )
        )
    for r, v in zip(records, embed([r["text"] for r in records]), strict=True):
        r["vector"] = v
    trials = []
    for c in cases:
        labels = c["tags"].split()
        for key in ("query_a", "query_b"):
            query = c[key] + " " + " ".join(LABELS[t] for t in labels)
            start = time.perf_counter()
            vec = embed([query], query=True)[0]
            timing = round((time.perf_counter() - start) * 1000, 2)
            outputs = {}
            for mode in MODES:
                items = rank(records, query, labels, mode=mode, k=len(records), qvec=vec)
                ids = [i["key"] for i in items]
                pos = ids.index(c["id"]) + 1 if c["id"] in ids else 0
                outputs[mode] = dict(rank=pos, top3=ids[:3])
            trials.append(
                dict(target=c["id"], query=query, embedding_ms=timing, output=outputs)
            )
    summary = {}
    for mode in MODES:
        ranks = [r["output"][mode]["rank"] for r in trials]
        n = len(ranks)
        summary[mode] = dict(
            hit1=sum(p == 1 for p in ranks),
            hit3=sum(1 <= p <= 3 for p in ranks),
            mrr=round(sum(1 / p for p in ranks if p) / n, 4),
            ndcg3=round(sum(1 / math.log2(p + 1) for p in ranks if 1 <= p <= 3) / n, 4),
        )
    print(
        json.dumps(
            dict(
                encoder=REV,
                documents=len(records),
                queries=len(trials),
                summary=summary,
                trials=trials,
            ),
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
