"""可复现的审核规则。模型选择工具，不能修改统计数字或越过审核。"""


def required(obs, params):
    needs = ["allocation", "uplift", "segments"]
    layer = obs.get("segments")
    if layer and len(layer["parts"]) > 1:
        if (
            layer["max_mix"] >= 2 - 1e-10
            or layer["reversal"]
            or params["focus"] == "robust"
        ):
            needs.append("standardize")
        if layer["reversal"] or params["focus"] == "robust":
            needs.extend(["sensitivity", "reweight"])
        if layer["reversal"] or layer["max_mix"] >= 10 - 1e-10:
            needs.append("contribution")
    return [name for name in needs if name not in obs]


def choices(obs, params):
    options = required(obs, params)
    if not options:
        # 数据不满足基础假设时停止扩展。证据齐全后不再重复探索低收益分支。
        if (
            obs["allocation"]["srm"]
            or obs["uplift"]["p"] is None
            or "reweight" in obs
            or "sensitivity" in obs
            or "standardize" in obs
        ):
            return ["finish"]
        options = ["finish"]
    if "segments" not in obs or "uplift" not in obs:
        return [key for key in options if key in ("allocation", "uplift", "segments")]
    if len(obs["segments"]["parts"]) > 1:
        for key in ("standardize", "sensitivity", "contribution", "reweight"):
            if key not in obs and key not in options:
                options.append(key)
    return options


def verdict(obs, params):
    u, s, a = obs["uplift"], obs["segments"], obs["allocation"]
    adjusted = obs.get("standardize", {}).get("adjusted")
    if a["srm"]:
        return (
            "stop",
            "分流比例异常，暂停评审",
            "核对随机分配日志和曝光去重口径，查清样本流失后重跑实验。",
        )
    if not a["reliable"] or u["p"] is None:
        return (
            "wait",
            "有效计数不足",
            "当前只展示观察到的差异。按预定样本量重新评估，避免反复查看后择时停止。",
        )
    if s["reversal"]:
        return (
            "stop",
            "出现辛普森反转，暂缓上线",
            "总体与每个人群的变化方向相反。先核对分层字段是否在实验前确定，再排查分组和埋点。",
        )
    if s["max_mix"] >= 2 - 1e-10 or (adjusted is not None and adjusted * u["gap"] < -1e-12):
        return (
            "stop",
            "人群构成有偏移，需复核",
            "检查各渠道入组规则。统一权重用于描述结构差异，不能直接证明因果。",
        )
    if u["high"] < 0:
        return (
            "stop",
            "B 版转化率下降",
            "暂停推广，检查漏斗各环节，并复核业务护栏指标。",
        )
    if obs.get("sensitivity", {}).get("flip"):
        return (
            "wait",
            "结果依赖特定人群",
            "移除某一层后方向发生变化，请核对该层的入组方式。",
        )
    if u["low"] > params["threshold"]:
        return (
            "pass",
            "达到预设门槛，可提交评审",
            "原始差的区间下界超过业务门槛。上线前仍需核对随机化、实验周期和护栏指标。",
        )
    return (
        "wait",
        "证据不足以支持上线",
        "原始差的区间下界未超过业务门槛。按预先设定的实验计划评估。",
    )
