"""统计工具。转化率用百分数表示，差值用百分点 (pp)。所有输入来自校验后的快照。"""

from math import erfc, sqrt

LABELS = {
    "allocation": "核对分流比例",
    "uplift": "测算总体差异",
    "segments": "拆解人群表现",
    "standardize": "统一人群权重",
    "sensitivity": "逐层剔除复算",
    "contribution": "定位结构变化来源",
    "reweight": "寻找反转临界点",
}


def totals(rows):
    return tuple(sum(r[k] for r in rows) for k in ("a_n", "a_yes", "b_n", "b_yes"))


def allocation(rows, params, previous):
    a, _, b, _ = totals(rows)
    q = params["expected_b"] / 100
    z = abs(b - (a + b) * q) / sqrt((a + b) * q * (1 - q))
    p = erfc(z / sqrt(2))
    reliable = (a + b) * min(q, 1 - q) >= 5
    observed = 100 * b / (a + b)
    flag = reliable and p < 0.001
    msg = "样本不足" if not reliable else ("分流比例异常" if flag else "未检出总体分流异常")
    return f"B 实际占 {observed:.2f}%，计划占 {q * 100:g}%。{msg}。", dict(
        observed_b=observed,
        expected_b=q * 100,
        srm_p=p if reliable else None,
        srm=flag,
        reliable=reliable,
        total=a + b,
    )


def uplift(rows, params, previous):
    a, x, b, y = totals(rows)
    ra, rb, pooled = x / a, y / b, (x + y) / (a + b)
    gap = rb - ra
    result = dict(
        a_n=a,
        b_n=b,
        a_rate=100 * ra,
        b_rate=100 * rb,
        gap=100 * gap,
        p=None,
        low=None,
        high=None,
    )
    if min(x, a - x, y, b - y) < 10:
        return f"原始差 {100 * gap:+.2f} pp。成功或失败计数过少，跳过正态近似。", result
    se = sqrt(pooled * (1 - pooled) * (1 / a + 1 / b))
    margin = 1.95996398454 * sqrt(ra * (1 - ra) / a + rb * (1 - rb) / b)
    result.update(
        p=erfc(abs(gap) / se / sqrt(2)),
        low=100 * (gap - margin),
        high=100 * (gap + margin),
    )
    return (
        f"B − A 为 {100 * gap:+.2f} pp，95% 区间 "
        f"[{result['low']:+.2f}, {result['high']:+.2f}] pp。"
    ), result


def segments(rows, params, previous):
    a, x, b, y = totals(rows)
    parts = []
    for r in rows:
        ra, rb = 100 * r["a_yes"] / r["a_n"], 100 * r["b_yes"] / r["b_n"]
        wa, wb = r["a_n"] / a, r["b_n"] / b
        parts.append(
            dict(
                name=r["segment"],
                a_rate=ra,
                b_rate=rb,
                gap=rb - ra,
                a_weight=100 * wa,
                b_weight=100 * wb,
            )
        )
    # 用整数交叉乘积判断严格反向，规避近零浮点误差。
    signs = [r["b_yes"] * r["a_n"] - r["a_yes"] * r["b_n"] for r in rows]
    reversal = all(s * (y * a - x * b) < 0 for s in signs)
    mix = max(abs(t["a_weight"] - t["b_weight"]) for t in parts)
    msg = "各层方向均与总体相反。" if reversal else "未见全部分层同时反向。"
    return f"{len(rows)} 个人群，最大占比差 {mix:.2f} pp。{msg}", dict(
        parts=parts, reversal=reversal, max_mix=mix
    )


def standardize(rows, params, previous):
    parts = previous["segments"]["parts"]
    # 对称分解：两组结构各占一半，使原始差 = 层内差 + 结构项。
    gap = sum((r["a_weight"] + r["b_weight"]) / 200 * r["gap"] for r in parts)
    mix = previous["uplift"]["gap"] - gap
    return f"同权后 B − A 为 {gap:+.2f} pp，结构项 {mix:+.2f} pp。", dict(
        adjusted=gap, composition=mix
    )


def sensitivity(rows, params, previous):
    gaps = []
    for i, row in enumerate(rows):
        a, x, b, y = totals(rows[:i] + rows[i + 1 :])
        gaps.append(dict(name=row["segment"], gap=100 * (y / b - x / a)))
    low, high = min(r["gap"] for r in gaps), max(r["gap"] for r in gaps)
    flip = any(r["gap"] * previous["uplift"]["gap"] < -1e-12 for r in gaps)
    return f"每次去掉一个人群，原始差范围为 {low:+.2f} 至 {high:+.2f} pp。", dict(
        removed=gaps, flip=flip
    )


def contribution(rows, params, previous):
    values = [
        dict(
            name=r["name"],
            contribution=(r["b_weight"] - r["a_weight"])
            * (r["a_rate"] + r["b_rate"])
            / 200,
        )
        for r in previous["segments"]["parts"]
    ]
    largest = max(values, key=lambda r: abs(r["contribution"]))
    return (
        f"结构项中，绝对贡献最大的人群为{largest['name']}（{largest['contribution']:+.2f} pp）。",
        dict(terms=values),
    )


def reweight(rows, params, previous):
    """只调整 B 的人群份额，沿 B 到 A 的直线插值，寻找零差的临界位置。"""
    start = previous["uplift"]["gap"]
    end = sum(t["gap"] * t["a_weight"] / 100 for t in previous["segments"]["parts"])
    crossing = None
    if start * end < -1e-12:
        crossing = 100 * start / (start - end)
    msg = (
        f"B 的人群结构向 A 靠拢 {crossing:.1f}% 时，总体差归零。"
        if crossing is not None
        else "沿当前路径未出现严格方向反转。"
    )
    return msg, dict(start=start, end=end, crossing=crossing)


TOOLS = {
    f.__name__: f
    for f in (
        allocation,
        uplift,
        segments,
        standardize,
        sensitivity,
        contribution,
        reweight,
    )
}
