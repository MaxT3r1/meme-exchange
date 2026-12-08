from __future__ import annotations

import asyncio
import random
import time

from . import config
from .db import get_db


def clamp(price: float, base_price: int) -> float:
    return max(base_price * 0.2, min(base_price * 8.0, price))


async def price_tick() -> None:
    """Один шаг рынка: цена двигается сделками и лёгким случайным дрейфом.

    Хайп на цену не влияет — он только поднимает мем в рекомендациях и медленно затухает.
    """
    async with get_db() as db:
        rows = await db.execute_fetchall("SELECT id, base_price, price, hype FROM memes")
        now = int(time.time())
        for row in rows:
            drift = random.gauss(0.0, 0.02)
            price = clamp(row["price"] * (1.0 + drift), row["base_price"])
            hype = int(row["hype"] * 0.99)
            await db.execute(
                "UPDATE memes SET prev_price=?, price=?, hype=? WHERE id=?",
                (row["price"], price, hype, row["id"]),
            )
            await db.execute(
                "INSERT INTO price_history(meme_id, price, ts) VALUES(?,?,?)",
                (row["id"], price, now),
            )
        await db.execute("DELETE FROM price_history WHERE ts < ?", (now - 2 * 86400,))
        await db.commit()


async def price_loop() -> None:
    while True:
        try:
            await price_tick()
        except Exception as exc:  # noqa: BLE001 - тикер не должен умирать
            print(f"[pricing] tick failed: {exc!r}")
        await asyncio.sleep(config.TICK_SECONDS)
