"""仅对本机的 TraceLift 发送合成调查。请使用独立测试库。"""

import argparse
import asyncio
import json
import math
import secrets
import time

import httpx


async def main(jobs, concurrency):
    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:8018/api/v1/", timeout=35, trust_env=False
    ) as c:
        cfg = (await c.get("config")).raise_for_status().json()
        credentials = {
            "name": "bench_" + secrets.token_hex(6),
            "password": secrets.token_urlsafe(16),
        }
        (await c.post("auth/register", json=credentials)).raise_for_status()
        lock = asyncio.Semaphore(concurrency)

        async def job(i):
            async with lock:
                t = time.perf_counter()
                try:
                    payload = cfg["examples"][i % 4]
                    row = (
                        (
                            await c.post(
                                "runs",
                                json=payload,
                                headers={"Idempotency-Key": f"job-{i}"},
                            )
                        )
                        .raise_for_status()
                        .json()
                    )
                    submitted = time.perf_counter() - t
                    while time.perf_counter() - t < 60:
                        data = (
                            (await c.get("runs/" + str(row["id"])))
                            .raise_for_status()
                            .json()
                        )
                        if data["status"] == "done":
                            if (
                                data["result"]["level"]
                                != ["stop", "pass", "stop", "wait"][i % 4]
                            ):
                                return None
                            return submitted, time.perf_counter() - t
                        if data["status"] == "failed":
                            return None
                        await asyncio.sleep(0.1)
                except httpx.HTTPError:
                    return None
                return None

        start = time.perf_counter()
        output = await asyncio.gather(*(job(i) for i in range(jobs)))
        seconds = time.perf_counter() - start
        good = [r for r in output if r]

        def pct(k, p):
            if not good:
                return None
            return round(sorted(x[k] for x in good)[math.ceil(len(good) * p) - 1] * 1000, 1)

        print(
            json.dumps(
                dict(
                    database=cfg["storage"],
                    celery=cfg["queue"],
                    jobs=jobs,
                    concurrency=concurrency,
                    successful=len(good),
                    failed=jobs - len(good),
                    seconds=round(seconds, 3),
                    jobs_per_second=round(len(good) / seconds, 2),
                    submit_p95_ms=pct(0, 0.95),
                    done_p50_ms=pct(1, 0.50),
                    done_p95_ms=pct(1, 0.95),
                ),
                indent=2,
            )
        )
        if len(good) != jobs:
            raise SystemExit(1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--jobs", type=int, default=40)
    parser.add_argument("--concurrency", type=int, default=5)
    args = parser.parse_args()
    if not 1 <= args.jobs <= 500 or not 1 <= args.concurrency <= 25:
        parser.error("任务数 1-500，并发数 1-25")
    asyncio.run(main(args.jobs, args.concurrency))
