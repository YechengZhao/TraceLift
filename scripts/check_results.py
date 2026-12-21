"""从明细重算打包快照，仅需标准库。"""

import json
import math

from snapshot import read, root


def main():
    if not __debug__:
        raise RuntimeError("Please run without -O")
    ui = json.loads((root / "app/static/evaluation.json").read_text("utf8"))
    search = read("retrieval")
    pipeline = read("pipeline")
    n = search["queries"]
    assert n == len(search["trials"]) == len(pipeline["trials"])
    for mode, stats in search["summary"].items():
        ranks = []
        hits = 0
        for row, report in zip(search["trials"], pipeline["trials"], strict=True):
            target = row["target"]
            assert report["target"] == "R" + target and report["query"] == row["query"]
            out = row["output"][mode]
            p = out["rank"]
            assert (out["top3"].index(target) + 1 if target in out["top3"] else 0) == (
                p if p <= 3 else 0
            )
            ranks.append(p)
            ids = report["output"][mode]
            assert len(ids) <= pipeline["quota"] and len(ids) == len(set(ids))
            hits += report["target"] in ids
        assert hits == pipeline["hit_counts"][mode] == ui["history"][mode]
        assert (
            stats
            == ui["retrieval"][mode]
            == dict(
                hit1=ranks.count(1),
                hit3=sum(1 <= p <= 3 for p in ranks),
                mrr=round(sum(1 / p for p in ranks if p) / n, 4),
                ndcg3=round(sum(1 / math.log2(p + 1) for p in ranks if 0 < p <= 3) / n, 4),
            )
        )
        print(mode, stats, "history slots", hits, "/", n)
    for index, key in enumerate(["model", "assist", "local"]):
        result = read(key)
        cases = result["cases"]
        assert len(cases) == result["total"] == 6
        assert sum(x["actual"] == x["expected"] for x in cases) == result["matched"]
        for row in cases:
            if row.get("proposal"):
                assert row["proposal"]["ref"] in row["citations"]
                assert row["proposal"]["tool"] in row["steps"]
        calls = sum(x["calls"] for x in cases)
        tokens = sum(x["prompt_tokens"] + x["completion_tokens"] for x in cases)
        retained = sum(bool(x.get("proposal")) for x in cases)
        assert (
            calls == result["model_calls"]
            and tokens == result["input_tokens"] + result["output_tokens"]
        )
        assert retained == result["referenced_proposals"]
        if index < 2:
            item = ui["models"][index]
            assert (calls, tokens, retained) == (
                item["calls"],
                item["tokens"],
                item["retained"],
            )
        print(key, calls, "HTTP requests", tokens, "tokens", retained, "proposals")
    end = []

    def p95(times):
        return sorted(times)[math.ceil(0.95 * len(times)) - 1]

    for i in range(6):
        row = read("load" + str(i + 1))
        ok = [r for r in row["trials"] if r["success"]]
        assert (
            len(ok)
            == row["jobs"]
            == len({r["rid"] for r in ok})
            == ui["load"][i]["completed"]
        )
        values = [r["end"] for r in ok]
        assert p95(values) == row["end_p95_ms"] == ui["load"][i]["end_p95_ms"]
        end.extend(values)
        dup = row["duplicates"]
        assert len(dup["received_ids"]) == dup["requests"] == 20
        assert len(set(dup["received_ids"])) == 1 and dup["conflict"] == 409
        assert len(dup["saved_steps"]) == len(set(dup["saved_steps"])) == 7
    assert p95(end) == ui["pooled_p95"]
    print(len(end), "jobs, pooled P95", p95(end), "ms")
    recovery = read("recovery")
    for path, field in [
        ("fault_trials", "model_faults_passed"),
        ("recovery_trials", "recoveries_passed"),
    ]:
        assert sum(x["passed"] for x in recovery[path]) == ui["recovery"][field]
    print("Snapshot checks passed.")


if __name__ == "__main__":
    main()
