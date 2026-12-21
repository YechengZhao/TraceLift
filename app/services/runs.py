import time

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.investigation import Run, timestamp
from app.schemas.investigation import NewRun, Review, parse_rows
from app.services.tools import LABELS


def create(db: Session, form: NewRun, owner_id: int, key: str | None = None) -> Run:
    params = form.model_dump(exclude={"title", "csv_text"})
    params["rows"] = parse_rows(form.csv_text)
    row = Run(
        title=form.title,
        params=params,
        owner_id=owner_id,
        request_id=key,
        touched=int(time.time()),
    )
    db.add(row)
    db.commit()

    return row


def find(db: Session, run_id: int, owner: int) -> Run:
    run = db.scalar(select(Run).where(Run.id == run_id, Run.owner_id == owner))
    if not run:
        raise HTTPException(404, "未找到调查")
    return run


def brief(run):
    return dict(
        id=run.id,
        title=run.title,
        created=run.created,
        status=run.status,
        result=run.result,
        review=run.review,
        mode=run.params["mode"],
    )


def describe(run):
    return dict(
        **brief(run),
        params=run.params,
        note=run.note,
        metrics=run.metrics,
        steps=[
            dict(
                tool=s.tool,
                label=LABELS[s.tool],
                source=s.source,
                summary=s.summary,
                evidence=s.evidence,
                elapsed_ms=s.elapsed_ms,
                number=s.number,
            )
            for s in run.steps
        ],
    )


def review(db: Session, run_id: int, form: Review, owner: int):
    # 条件更新避免两位复核者同时提交时覆盖首条意见。
    find(db, run_id, owner)
    result = db.execute(
        update(Run)
        .where(
            Run.id == run_id,
            Run.owner_id == owner,
            Run.status == "done",
            Run.review.is_(None),
        )
        .values(review={**form.model_dump(), "created": timestamp()})
    )
    if result.rowcount != 1:
        raise HTTPException(409, "仅已完成且未复核的调查可以提交一次复核")
    db.commit()
    db.expire_all()
    return describe(find(db, run_id, owner))


def md_escape(value):
    import re

    val = (
        " ".join(str(value).split())
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )
    return re.sub(r"([\\`*_{}\[\]()#+.!|~-])", r"\\\1", val)


def report(run):
    p, r = run.params, run.result
    lines = [
        f"# {md_escape(run.title)}",
        "",
        f"TraceLift · #{run.id} · {run.created}",
        "",
        "## " + r["heading"],
        "",
        r["next_step"],
        "",
        f"计划 B 占比 {p['expected_b']}% · 业务门槛 {p['threshold']} pp · {p['focus']}",
        run.note,
        "",
        "## 调查证据",
        "",
    ]
    for step in run.steps:
        lines.extend(
            [
                f"{step.number}. **{LABELS[step.tool]}** ({step.source})  {md_escape(step.summary)}"
            ]
        )
        if step.tool == "uplift":
            u = step.evidence
            lines += [
                f"   A {u['a_rate']:.2f}% · B {u['b_rate']:.2f}% · 双侧 p = {u['p'] if u['p'] is not None else '未计算'}"
            ]
        if step.tool == "allocation":
            lines += [
                f"   SRM p = {step.evidence['srm_p'] if step.evidence['srm_p'] is not None else '未计算'}"
            ]
    lines.extend(diagnostic_lines(r))
    lines.extend(["", "## 参考依据", ""])
    for src in r.get("references", []):
        lines.extend(
            [
                "- "
                + md_escape(
                    src.get("key", "") + " " + src["title"] + " " + src.get("location", "")
                )
                + " · "
                + md_escape(src["text"])
            ]
        )
    lines.extend(
        [
            "",
            "## 执行记录",
            "",
            f"耗时 {run.metrics.get('elapsed_ms', 0)} ms，模型请求 {run.metrics.get('calls', 0)} 次，回退 {run.metrics.get('fallback', False)}",
        ]
    )
    if r["advice"] and not r.get("diagnosis"):
        lines.extend(["", "模型建议（待核查）", md_escape(r["advice"])])
    lines += [
        "",
        "## 分层快照",
        "",
        "|人群|A 转化 / 总数|B 转化 / 总数|B − A (pp)|",
        "|---|---:|---:|---:|",
    ]
    for t in p["rows"]:
        gap = 100 * (t["b_yes"] / t["b_n"] - t["a_yes"] / t["a_n"])
        lines.append(
            f"|{md_escape(t['segment'])}|{t['a_yes']} / {t['a_n']}|{t['b_yes']} / {t['b_n']}|{gap:+.2f}|"
        )
    lines.extend(["", "## 人工复核", ""])
    if run.review:
        lines.extend(
            [
                "已确认" if run.review["decision"] == "ack" else "要求重查",
                run.review["created"],
                md_escape(run.review["comment"]),
                md_escape(run.review.get("lesson", "")),
            ]
        )
    else:
        lines.append("待复核")
    lines += [
        "",
        "## 使用边界",
        "",
        "固定样本、独立用户、互斥实验前分层。SRM 阈值 0.001。"
        "总体差为双侧两比例 z 检验，区间为未合并方差的 95% Wald 区间。"
        "同权差按两组人群份额的均值加权，仅为描述性分解。结论需人工复核。",
    ]
    return "\n".join(lines) + "\n"


def diagnostic_lines(result):
    data = result.get("diagnosis", {})
    if not data:
        return []
    lines = ["", "## 待验证的解释", "", data["boundary"]]
    for item in data["items"]:
        source = "模型提议" if item["source"] == "model" else "规则提示"
        lines.extend(
            [
                "",
                f"### {source} · {md_escape(item['hypothesis'])}",
                "",
                "核查　" + md_escape(item["check"]),
                "",
                "反证与后续　" + md_escape(item["against"]),
                "",
                "统计工具　"
                + md_escape(item["tool"])
                + "　参考　"
                + md_escape(item.get("ref") or "无直接匹配"),
            ]
        )
    return lines
