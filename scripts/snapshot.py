"""从本地评测产物生成前端可公开的指标，绝不导出用户数据。"""

import json
import math
from pathlib import Path

root = Path(__file__).resolve().parents[1]


def read(name):
    return json.loads((root / "docs" / "v3" / (name + ".json")).read_text("utf8"))


def main():
    data = dict(retrieval=read("retrieval")["summary"], models=[], load=[])
    data["history"] = read("pipeline")["hit_counts"]
    for key, name in (("model", "逐轮决策"), ("assist", "收尾诊断")):
        m = read(key)
        data["models"].append(
            dict(
                name=name,
                calls=m["model_calls"],
                tokens=m["input_tokens"] + m["output_tokens"],
                retained=m["referenced_proposals"],
            )
        )
    end = []
    for i in range(1, 7):
        row = read("load" + str(i))
        data["load"].append({k: row[k] for k in ["completed", "end_p95_ms", "throughput"]})
        end.extend(t["end"] for t in row["trials"] if t["success"])
    data["pooled_p95"] = sorted(end)[math.ceil(0.95 * len(end)) - 1]
    data["recovery"] = {k: v for k, v in read("recovery").items() if isinstance(v, int)}
    output = json.dumps(data, ensure_ascii=False, indent=2)
    (root / "app/static/evaluation.json").write_text(output + "\n", encoding="utf8")
    print(output)


if __name__ == "__main__":
    main()
