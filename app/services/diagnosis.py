"""把统计事实、备选解释和可证伪的核查项分开。模型只能提出假设。"""

from app.services.retrieval import tags

PLANS = {
    "allocation": (
        "allocation",
        "两组在分配或上报环节可能有差异",
        "按实验桶比对分配、曝光和入仓人数",
        "若三层比例都正常，回查汇总过滤与去重。",
    ),
    "sparse": (
        "uplift",
        "样本或观察期可能不足",
        "查成功及失败计数，核实转化观察窗是否成熟",
        "若窗口完整，重新评估所需样本和检验方法。",
    ),
    "reversal": (
        "segments",
        "高转化人群在两组中的占比不同，可能改变总体方向",
        "将实验前人群快照与入组时间关联，核对同权差",
        "若分层由实验后行为决定，须用实验前快照重算。",
    ),
    "mix": (
        "segments",
        "两版可能覆盖了不同的获客渠道",
        "按渠道、批次、实验桶交叉统计入组人数",
        "若渠道构成一致，再查分桶键与跨端身份映射。",
    ),
    "sensitive": (
        "sensitivity",
        "少数人群可能主导方向",
        "复核逐层剔除结果和该层样本规模",
        "若扩大样本后方向稳定，重新评估单一人群影响。",
    ),
    "general": (
        "uplift",
        "主指标未必反映完整业务收益",
        "核实观察期和退款、留存等护栏",
        "若护栏恶化，需单独评估代价。",
    ),
}


def build(state):
    obs = state["obs"]
    facts = [
        dict(tool="uplift", text=f"总体差 {obs['uplift']['gap']:+.2f} pp"),
        dict(tool="segments", text=f"最大人群占比差 {obs['segments']['max_mix']:.2f} pp"),
        dict(tool="allocation", text=f"实验组流量 {obs['allocation']['observed_b']:.2f}%"),
    ]
    if "standardize" in obs:
        facts.append(
            dict(
                tool="standardize", text=f"同权差 {obs['standardize']['adjusted']:+.2f} pp"
            )
        )
    refs = state["references"]
    items = []
    model = state["metrics"].get("proposal")
    if model and state["source"] == "model" and state["advice"]:
        items.append(dict(**model, source="model"))
    for label in tags(obs):
        tool, reason, check, against = PLANS[label]
        ref = next((r["key"] for r in refs if label in r["tags"]), None)
        items.append(
            dict(
                tool=tool,
                hypothesis=reason,
                check=check,
                against=against,
                ref=ref,
                source="rule",
            )
        )
    return dict(
        facts=facts,
        items=items,
        boundary="仅凭分层汇总无法确认根因。需用实验前快照或原始日志核验。",
    )
