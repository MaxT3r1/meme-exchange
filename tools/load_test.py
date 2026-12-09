"""Нагрузочная проверка денежных ручек.

  set LOAD_DB=data/test.db
  set LOAD_SCENARIO=buy|sell|withdraw|withdraw_multi
  python tools/load_test.py

Для withdraw_multi: LOAD_AUTH=1, LOAD_TOKEN=<bot token>, DEV_MODE=0.
"""
import asyncio
import hashlib
import hmac
import json
import os
import sqlite3
import statistics
import time
import urllib.parse

import aiohttp

BASE = os.getenv("LOAD_BASE", "http://127.0.0.1:8055")
N = int(os.getenv("LOAD_N", "150"))
DB = os.getenv("LOAD_DB", "")
SCENARIO = os.getenv("LOAD_SCENARIO", "buy")
AUTH = os.getenv("LOAD_AUTH", "0") == "1"
TOKEN = os.getenv("LOAD_TOKEN", "")


def signed_init(tg_id: int) -> str:
    pairs = {
        "auth_date": str(int(time.time())),
        "query_id": "AAE",
        "user": json.dumps({"id": tg_id, "first_name": "Load", "username": f"load{tg_id}"}),
    }
    check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest()
    pairs["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urllib.parse.urlencode(pairs)


def prepare_db() -> None:
    if not DB:
        return
    conn = sqlite3.connect(DB)
    if SCENARIO == "withdraw_multi":
        for index in range(N):
            conn.execute(
                "INSERT INTO users(tg_id, username, first_name, balance, paid_balance)"
                " VALUES(?,?,?,?,?) ON CONFLICT(tg_id) DO UPDATE SET"
                " balance=excluded.balance, paid_balance=excluded.paid_balance",
                (200000 + index, f"load{index}", "Load", 10**12, 10**12),
            )
    else:
        conn.execute(
            "UPDATE users SET balance=100000000000000, paid_balance=100000000000000"
            " WHERE tg_id=1"
        )
    conn.commit()
    conn.close()


async def main() -> None:
    prepare_db()
    timeout = aiohttp.ClientTimeout(total=90)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        headers = {"X-Telegram-Init-Data": signed_init(200000)} if AUTH else {}
        async with session.get(BASE + "/api/market", headers=headers) as response:
            market = await response.json()
        if not market.get("memes"):
            raise SystemExit("market is empty")
        meme_id = market["memes"][0]["id"]

        if SCENARIO == "sell":
            async with session.post(
                BASE + "/api/buy",
                json={"meme_id": meme_id, "amount": N + 10},
                headers=headers,
            ) as response:
                if response.status != 200:
                    raise SystemExit(f"setup buy failed: {await response.text()}")

        async def call(index: int):
            started = time.perf_counter()
            if SCENARIO == "buy":
                request = session.post(
                    BASE + "/api/buy", json={"meme_id": meme_id, "amount": 1}, headers=headers
                )
            elif SCENARIO == "sell":
                request = session.post(
                    BASE + "/api/sell", json={"meme_id": meme_id, "amount": 1}, headers=headers
                )
            elif SCENARIO == "withdraw":
                request = session.post(
                    BASE + "/api/withdraw", json={"stars": 100}, headers=headers
                )
            elif SCENARIO == "withdraw_multi":
                request = session.post(
                    BASE + "/api/withdraw",
                    json={"stars": 100},
                    headers={"X-Telegram-Init-Data": signed_init(200000 + index)},
                )
            else:
                raise SystemExit(f"unknown scenario: {SCENARIO}")
            async with request as response:
                await response.read()
                return response.status, time.perf_counter() - started

        started = time.perf_counter()
        results = await asyncio.gather(*[call(i) for i in range(N)])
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
