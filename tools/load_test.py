"""Нагрузочная проверка денежных ручек.

Запуск против локального DEV_MODE=1 сервера:
  set LOAD_DB=data/test.db
  set LOAD_SCENARIO=buy   # buy | sell | withdraw
  python tools/load_test.py
"""
import asyncio
import json
import os
import sqlite3
import statistics
import time

import aiohttp

BASE = os.getenv("LOAD_BASE", "http://127.0.0.1:8054")
N = int(os.getenv("LOAD_N", "150"))
DB = os.getenv("LOAD_DB", "")
SCENARIO = os.getenv("LOAD_SCENARIO", "buy")


def prepare_balance() -> None:
    if not DB:
        return
    conn = sqlite3.connect(DB)
    conn.execute(
        "UPDATE users SET balance=100000000000000, paid_balance=100000000000000"
        " WHERE tg_id=1"
    )
    conn.commit()
    conn.close()


async def main() -> None:
    prepare_balance()
    timeout = aiohttp.ClientTimeout(total=90)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(BASE + "/api/market") as response:
            market = await response.json()
        if not market.get("memes"):
            raise SystemExit("market is empty")
        meme_id = market["memes"][0]["id"]

        if SCENARIO == "sell":
            async with session.post(
                BASE + "/api/buy", json={"meme_id": meme_id, "amount": N + 10}
            ) as response:
                if response.status != 200:
                    raise SystemExit(f"setup buy failed: {await response.text()}")

        async def call():
            started = time.perf_counter()
            if SCENARIO == "buy":
                request = session.post(BASE + "/api/buy", json={"meme_id": meme_id, "amount": 1})
            elif SCENARIO == "sell":
                request = session.post(BASE + "/api/sell", json={"meme_id": meme_id, "amount": 1})
            elif SCENARIO == "withdraw":
                request = session.post(BASE + "/api/withdraw", json={"stars": 100})
            else:
                raise SystemExit(f"unknown scenario: {SCENARIO}")
            async with request as response:
                await response.read()
                return response.status, time.perf_counter() - started

        started = time.perf_counter()
        results = await asyncio.gather(*[call() for _ in range(N)])
        total = time.perf_counter() - started

    latencies = sorted(latency for _, latency in results)
    statuses = {}
    for status, _ in results:
        statuses[status] = statuses.get(status, 0) + 1
    p50 = statistics.median(latencies)
    p95 = latencies[int(len(latencies) * 0.95) - 1]
    print(json.dumps({
        "scenario": SCENARIO,
        "requests": N,
        "seconds": round(total, 2),
        "rps": round(N / total, 1),
        "statuses": statuses,
        "p50_ms": round(p50 * 1000, 1),
        "p95_ms": round(p95 * 1000, 1),
    }))


if __name__ == "__main__":
    asyncio.run(main())
