"""LangGraph 负责条件路由，数据库存储已完成的工具证据和任务租约。"""

import logging
import time
from typing import TypedDict
from uuid import uuid4

from langgraph.graph import END, START, StateGraph
from sqlalchemy import select, update
from sqlalchemy.exc import OperationalError

from app.core import config
from app.db.session import SessionLocal
from app.models.investigation import Run, Step
from app.services import diagnosis, planner
from app.services.policy import choices, verdict
from app.services.retrieval import retrieve, tags
from app.services.tools import TOOLS

logger = logging.getLogger(__name__)
LEASE = 180


class State(TypedDict, total=False):
    rid: int
    owner: int
    claim: str
    params: dict
    obs: dict
    metrics: dict
    note: str
    references: list
    tool: str
    source: str
    advice: str
    start: float
    tick: float
    search_query: str
    research: dict


def persist(state, *, step=None, result=None):
    """每次提交同时核验租约。模型等待期间不占连接池。"""
    metrics = dict(state["metrics"])
    metrics["elapsed_ms"] = round((time.perf_counter() - state["start"]) * 1000)
    values = dict(metrics=metrics, note=state["note"], touched=int(time.time()))
    if result is not None:
        values.update(status="done", result=result, claim=None)
    with SessionLocal() as db:
        check = db.execute(
            update(Run)
            .where(
                Run.id == state["rid"], Run.claim == state["claim"], Run.status == "running"
            )
            .values(**values)
        )
        if check.rowcount != 1:
            raise RuntimeError("任务租约已失效")
        if step is not None:
            db.add(step)
        db.commit()


def collect(state: State):
    """只有证据足以结束调查时才检索，避免反复编码未完成的分析。"""
    if "finish" not in choices(state["obs"], state["params"]):
        return {}
    report = retrieve(
        state["owner"],
        state["rid"],
        state["obs"],
        state["params"].get("context", ""),
        state.get("search_query", ""),
    )
    refs = report.pop("hits")
    report["follow_up"] = state.get("search_query", "")
    return {"references": refs, "research": report}


def plan(state: State):
    opts = choices(state["obs"], state["params"])
    stats = dict(state["metrics"])
    tool, advice, source = opts[0], "", "local"
    tick = time.perf_counter()
    note = state["note"]
    refs = state["references"]
    # 定向补查一次，不允许形成无限的检索循环。保留下一次收尾预算。
    if (
        "finish" in opts
        and not stats.get("searched")
        and stats["calls"] + 1 < config.MAX_CALLS
        and state["params"]["mode"] == "model"
        and not stats["fallback"]
    ):
        opts = [*opts, "search"]
    search_query = state.get("search_query", "")
    mode = state["params"]["mode"]
    ask = mode == "model" or (mode == "assist" and "finish" in opts)
    if mode == "assist" and ask:
        opts = ["finish"]
    if ask and not stats["fallback"]:
        if stats["calls"] >= config.MAX_CALLS:
            note = "达到模型请求次数上限，已改用本地策略。"
            stats["fallback"] = True
        else:
            stats["calls"] += 1
            try:
                tool, advice = planner.choose(
                    opts, state["obs"], state["params"], refs, stats
                )
                source = "model"
                if any(
                    term in advice.lower()
                    for term in ("上线", "发布", "下线", "全量推广", "launch", "deploy")
                ):
                    stats["blocked_advice"] = True
                    advice = ""
            except Exception as exc:
                stats.update(fallback=True, complete=False, reason=type(exc).__name__)
                tool = opts[0]
                note = "模型请求失败或返回的调用不合规，后续已切换为本地策略。"
    if stats.get("proposal") and not stats.get("quality_reason"):
        item = stats["proposal"]
        if (
            item["hypothesis"] in ("可能原因", "待验证的可能原因")
            or item["check"] in ("观察日志", "查看数据", "核对日志", "核查数据")
            or item["hypothesis"] in item["against"]
            or len(set(item.values())) != 5
        ):
            stats["quality_reason"] = "建议空泛或假设与反证重复"
            stats.pop("proposal")
            advice = ""
    if tool == "search":
        stats["searched"] = True
        search_query = advice
        advice = ""
    if stats["calls"] and stats["complete"] and config.INPUT_PRICE and config.OUTPUT_PRICE:
        stats["estimated_cny"] = round(
            (
                stats["prompt_tokens"] * float(config.INPUT_PRICE)
                + stats["completion_tokens"] * float(config.OUTPUT_PRICE)
            )
            / 1e6,
            8,
        )
    else:
        stats["estimated_cny"] = None
    return dict(
        search_query=search_query,
        tool=tool,
        source=source,
        advice=advice,
        tick=tick,
        note=note,
        metrics=stats,
        references=refs,
    )


def execute(state: State):
    name = state["tool"]
    obs = state["obs"]
    summary, evidence = TOOLS[name](state["params"]["rows"], state["params"], obs)
    step = Step(
        run_id=state["rid"],
        number=len(obs) + 1,
        source=state["source"],
        tool=name,
        summary=summary,
        evidence=evidence,
        elapsed_ms=round((time.perf_counter() - state["tick"]) * 1000),
    )
    persist(state, step=step)
    return {"obs": {**obs, name: evidence}}


def finalize(state: State):
    level, heading, next_step = verdict(state["obs"], state["params"])
    result = dict(
        level=level,
        heading=heading,
        next_step=next_step,
        advice=state["advice"],
        finish_by=state["source"],
        references=state["references"],
        tags=tags(state["obs"]),
        retrieval=state.get("research", {}),
        diagnosis=diagnosis.build(state),
    )
    persist(state, result=result)
    return {}


def build_graph():
    graph = StateGraph(State)
    graph.add_node("collect", collect)
    graph.add_node("plan", plan)
    graph.add_node("execute", execute)
    graph.add_node("finalize", finalize)
    graph.add_edge(START, "collect")
    graph.add_edge("collect", "plan")
    graph.add_conditional_edges(
        "plan",
        lambda s: {"finish": "finalize", "search": "collect"}.get(s["tool"], "execute"),
        ["finalize", "collect", "execute"],
    )
    graph.add_edge("execute", "collect")
    graph.add_edge("finalize", END)
    return graph.compile()


GRAPH = build_graph()


def fail(rid, claim, note, retry=False):
    with SessionLocal() as db:
        db.execute(
            update(Run)
            .where(Run.id == rid, Run.claim == claim, Run.status == "running")
            .values(
                status="queued" if retry else "failed",
                claim=None,
                note=note,
                touched=int(time.time()),
            )
        )
        db.commit()


def investigate(run_id: int, retry=False):
    token = uuid4().hex
    try:
        with SessionLocal() as db:
            acquired = db.execute(
                update(Run)
                .where(Run.id == run_id, Run.status == "queued")
                .values(status="running", claim=token, touched=int(time.time()))
            )
            db.commit()
            if acquired.rowcount != 1:
                return
            run = db.scalar(select(Run).where(Run.id == run_id, Run.claim == token))
            metrics = run.metrics or dict(
                calls=0,
                prompt_tokens=0,
                completion_tokens=0,
                complete=True,
                fallback=False,
                model=config.MODEL if run.params["mode"] != "local" else None,
            )
            state = State(
                rid=run.id,
                owner=run.owner_id,
                claim=token,
                params=run.params,
                obs={s.tool: s.evidence for s in run.steps},
                metrics=metrics,
                note=run.note,
                references=[],
                start=time.perf_counter() - metrics.get("elapsed_ms", 0) / 1000,
            )
        GRAPH.invoke(state, {"recursion_limit": 32, "callbacks": []})
    except OperationalError:
        fail(run_id, token, "" if retry else "数据库暂不可用，请重跑。", retry)
        if retry:
            raise
    except Exception:
        logger.exception("Investigation failed: %s", run_id)
        fail(run_id, token, "调查中断，可从原数据重新发起。")
