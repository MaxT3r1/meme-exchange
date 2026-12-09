from __future__ import annotations

import asyncio
import random
import time

from . import config
from .db import get_db
from .money import money_operation


def clamp(price: float, base_price: int) -> float:
    return max(config.MIN_PRICE, min(base_price * config.MAX_PRICE_MULT, price))


@money_operation
async def price_tick() -> None:
    """Цена двигается сделками и слабым случайным шумом. К базовой не возвращается."""
    async with get_db() as db:
        rows = await db.execute_fetchall(
            "SELECT m.id, m.base_price, m.price, m.hype,"
            " (SELECT MAX(ts) FROM price_history h WHERE h.meme_id = m.id) AS last_ts"
            " FROM memes m"
        )
    now = int(time.time())
    async with get_db() as db:
        for row in rows:
            drift = random.uniform(-config.PRICE_NOISE, config.PRICE_NOISE)
            price = clamp(row["price"] * (1.0 + drift), row["base_price"])
            hype = int(row["hype"] * 0.99)
            await db.execute(
                "UPDATE memes SET prev_price=?, price=?, hype=? WHERE id=?",
                (row["price"], price, hype, row["id"]),
            )
            last_ts = row["last_ts"]
            if abs(price - row["price"]) >= 0.01 and (last_ts is None or now - last_ts >= config.HISTORY_INTERVAL):
                await db.execute(
                    "INSERT INTO price_history(meme_id, price, ts) VALUES(?,?,?)",
                    (row["id"], price, now),
                )
        await db.execute("DELETE FROM price_history WHERE ts < ?", (now - 32 * 86400,))
        await db.commit()


async def price_loop() -> None:
    while True:
        try:
            await price_tick()
        except Exception as exc:  # noqa: BLE001 - тикер не должен умирать
            print(f"[pricing] tick failed: {exc!r}")
        await asyncio.sleep(config.TICK_SECONDS)
