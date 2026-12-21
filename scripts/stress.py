"""在独立的本机测试服务运行。并发批量提交，核验结果和幂等一致性，保存每条耗时。"""

import argparse
import asyncio
import json
import math
import secrets
import time

import httpx


def pct(values, p):
    return round(sorted(values)[math.ceil(len(values) * p) - 1], 2) if values else None


async def main(port, jobs, limit, duplicates):
    async with httpx.AsyncClient(
        base_url=f"http://127.0.0.1:{port}/api/v1/", timeout=60, trust_env=False
    ) as client:
        cfg = (await client.get("config")).raise_for_status().json()
        account = "bench_" + secrets.token_hex(7)
        (
            await client.post(
                "auth/register",
                json={"name": account, "password": secrets.token_urlsafe(18)},
            )
        ).raise_for_status()
        throttle = asyncio.Semaphore(limit)

        async def job(i):
            async with throttle:
                start = time.perf_counter()
                try:
                    payload = cfg["examples"][i % 4]
                    post = await client.post(
                        "runs", json=payload, headers={"Idempotency-Key": f"new-{i}"}
                    )
                    rid = post.raise_for_status().json()["id"]
                    submit = (time.perf_counter() - start) * 1000
                    while time.perf_counter() - start < 90:
                        row = (await client.get(f"runs/{rid}")).raise_for_status().json()
                        if row["status"] in ("done", "failed"):
                            names = [s["tool"] for s in row["steps"]]
                            level = (row["result"] or {}).get("level")
                            expected = ["stop", "pass", "stop", "wait"][i % 4]
                            valid = (
                                level == expected
                                and len(names) == len(set(names))
                                and not row["result"]["retrieval"]["degraded"]
                            )
                            return dict(
                                i=i,
                                rid=rid,
                                level=level,
                                success=valid,
                                submit=round(submit, 2),
                                end=round((time.perf_counter() - start) * 1000, 2),
                            )
                        await asyncio.sleep(0.08)
                    return dict(i=i, success=False, error="timeout")
                except Exception as e:
                    return dict(i=i, success=False, error=type(e).__name__)

        start = time.perf_counter()
        data = await asyncio.gather(*(job(i) for i in range(jobs)))
        elapsed = time.perf_counter() - start
        matches = [r for r in data if r["success"]]
        header = {"Idempotency-Key": "same-payload"}
        posts = await asyncio.gather(
            *(
                client.post("runs", json=cfg["examples"][0], headers=header)
                for _ in range(duplicates)
            )
        )
        ids = [p.json()["id"] for p in posts if p.status_code == 202]
        conflict = await client.post("runs", json=cfg["examples"][1], headers=header)
        final = {}
        for _ in range(250):
            if not ids:
                break
            final = (await client.get(f"runs/{ids[0]}")).json()
            if final.get("status") == "done":
                break
            await asyncio.sleep(0.1)
        result = dict(
            storage=cfg["storage"],
            queue=cfg["queue"],
            jobs=jobs,
            in_flight=limit,
            seconds=round(elapsed, 3),
            completed=len(matches),
            throughput=round(len(matches) / elapsed, 3),
            **{
                f"{name}_p{p}_ms": pct([m[name] for m in matches], p / 100)
                for name in ["submit", "end"]
                for p in [50, 95, 99]
            },
            duplicates=dict(
                requests=duplicates,
                received_ids=ids,
                unique_ids=len(set(ids)),
                conflict=conflict.status_code,
                saved_steps=[s["tool"] for s in final.get("steps", [])],
            ),
            trials=data,
        )
        print(json.dumps(result, indent=2))
        assert len(matches) == jobs and len({m["rid"] for m in matches}) == jobs
        assert len(ids) == duplicates and len(set(ids)) == 1 and conflict.status_code == 409
        assert (
            final["status"] == "done"
            and len({s["tool"] for s in final["steps"]}) == len(final["steps"]) == 7
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8018)
    parser.add_argument("--jobs", type=int, default=100)
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--duplicates", type=int, default=20)
    args = parser.parse_args()
    if (
        not 1 <= args.jobs <= 500
        or not 1 <= args.concurrency <= 30
        or not 1 <= args.duplicates <= 50
    ):
        parser.error("最大 500 个任务、30 个在途、50 次同键请求")
    asyncio.run(main(args.port, args.jobs, args.concurrency, args.duplicates))
