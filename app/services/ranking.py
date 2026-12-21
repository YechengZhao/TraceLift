"""精确余弦、BM25、风险标签独立排序。RRF 在名次空间融合，保留每条证据的原始分。"""

import math
import re
from collections import Counter

import numpy as np

MODES = ("tags", "bm25", "dense", "hybrid", "rerank")


def terms(text):
    # 中文用相邻双字，英文保留完整的业务缩写、日志字段。
    for piece in re.findall(r"[a-z0-9_]+|[一-鿿]+", text.lower()):
        if piece.isascii() or len(piece) == 1:
            yield piece
        else:
            for i in range(len(piece) - 1):
                yield piece[i : i + 2]


def bm25(query, corpus):
    docs = [Counter(terms(text)) for text in corpus]
    df = Counter(w for doc in docs for w in doc)
    words = set(terms(query))
    avg = sum(d.total() for d in docs) / max(1, len(docs)) or 1
    scores = []
    for doc in docs:
        k = 1.2 * (0.25 + 0.75 * doc.total() / avg)
        scores.append(
            sum(
                math.log1p((len(docs) - df[w] + 0.5) / (df[w] + 0.5))
                * doc[w]
                * 2.2
                / (doc[w] + k)
                for w in sorted(words & doc.keys())
            )
        )
    return scores


def rank(records, text, labels, *, mode="hybrid", k=5, qvec=None):
    if not records:
        return []
    if mode not in MODES:
        raise ValueError(mode)
    if mode == "rerank":
        # 先用 RRF 缩小范围。按来源分别取候选，避免手册挤掉用户案例。
        pool = rank(records, text, labels, mode="hybrid", k=len(records), qvec=qvec)
        kept = []
        counts = Counter()
        for item in pool:
            group = item.get("kind", "history")
            if counts[group] >= 10:
                continue
            counts[group] += 1
            item["scores"]["rrf"] = item["score"]
            if qvec is not None:
                item["score"] = round(
                    0.9 * item["scores"].get("dense", 0) + 0.1 * item["score"] * 21 / 2.45,
                    6,
                )
            kept.append(item)
        return sorted(kept, key=lambda r: -r["score"])[:k]
    labels = set(labels)
    components = {}
    if mode in ("tags", "hybrid"):
        components["tags"] = [
            len(labels & set(r["tags"])) / max(1, len(labels | set(r["tags"])))
            for r in records
        ]
    if mode in ("bm25", "hybrid"):
        components["bm25"] = bm25(text, [r["title"] + " " + r["text"] for r in records])
    if mode in ("dense", "hybrid") and qvec is not None:
        components["dense"] = [
            float(np.dot(qvec, r["vector"])) if r.get("vector") is not None else 0
            for r in records
        ]
    scores = [0.0] * len(records)
    debug = [{} for _ in records]
    for name, values in components.items():
        order = sorted(range(len(records)), key=lambda i: -values[i])
        previous = None
        for pos, i in enumerate(order, 1):
            value = values[i]
            debug[i][name] = round(value, 5)
            # 不给零词面命中、零标签重合或过弱的语义相似性投票。阈值是本项目启发式。
            if value <= (0.43 if name == "dense" else 0):
                continue
            if previous != value:
                rank_no = pos
                previous = value
            debug[i][name + "_rank"] = rank_no
            if mode == "hybrid" and rank_no <= 30:
                weight = {"tags": 0.45, "bm25": 1.0, "dense": 1.0}[name]
                scores[i] += weight / (20 + rank_no)
            elif mode != "hybrid":
                scores[i] = value
    results = []
    for i in sorted(range(len(records)), key=lambda i: -scores[i]):
        if scores[i] <= 0:
            continue
        item = {key: v for key, v in records[i].items() if key != "vector"}
        item.update(score=round(scores[i], 7), scores=debug[i])
        results.append(item)
        if len(results) == k:
            break
    return results
