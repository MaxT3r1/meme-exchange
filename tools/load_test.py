"""Нагрузочная проверка денежных ручек.

Запуск против локального DEV_MODE=1 сервера:
  set LOAD_DB=data/test.db
  python tools/load_test.py
"""
import asyncio
import json
import os
import sqlite3
import statistics
import time

import aiohttp

BASE = os.getenv("LOAD_BASE", "http://127.0.0.1:8052")
N = int(os.getenv("LOAD_N", "150"))
DB = os.getenv("LOAD_DB", "")


def raise_balance() -> None:
    if not DB:
        return
    conn = sqlite3.connect(DB)
    conn.execute("UPDATE users SET balance=1000000000000, paid_balance=0 WHERE tg_id=1")
    conn.commit()
    conn.close()


async def main() -> None:
    raise_balance()
    timeout = aiohttp.ClientTimeout(total=60)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.get(BASE + "/api/market") as response:
            market = await response.json()
        if not market.get("memes"):
            raise SystemExit("market is empty")
        meme_id = market["memes"][0]["id"]

        async def buy():
            started = time.perf_counter()
            async with session.post(
                BASE + "/api/buy", json={"meme_id": meme_id, "amount": 1}
            ) as response:
                await response.read()
                return response.status, time.perf_counter() - started

        started = time.perf_counter()
        results = await asyncio.gather(*[buy() for _ in range(N)])
        total = time.perf_counter() - started

    latencies = sorted(latency for _, latency in results)
    statuses = {}
    for status, _ in results:
        statuses[status] = statuses.get(status, 0) + 1
    p50 = statistics.median(latencies)
    p95 = latencies[int(len(latencies) * 0.95) - 1]
    print(json.dumps({
        "requests": N,
        "seconds": round(total, 2),
        "rps": round(N / total, 1),
        "statuses": statuses,
        "p50_ms": round(p50 * 1000, 1),
        "p95_ms": round(p95 * 1000, 1),
    }))


if __name__ == "__main__":
    asyncio.run(main())
