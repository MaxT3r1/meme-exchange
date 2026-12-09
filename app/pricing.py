from __future__ import annotations

import asyncio
import time

from . import config
from .db import get_db
from .money import money_operation


@money_operation
async def price_tick() -> None:
    """AMM: цена двигается только сделками. Тикер только гасит хайп и чистит историю."""
    async with get_db() as db:
        rows = await db.execute_fetchall("SELECT id, hype FROM memes")
        for row in rows:
            hype = int((row["hype"] or 0) * 0.99)
            if hype != row["hype"]:
                await db.execute("UPDATE memes SET hype=? WHERE id=?", (hype, row["id"]))
        await db.execute(
            "DELETE FROM price_history WHERE ts < ?", (int(time.time()) - 32 * 86400,)
        )
        await db.commit()


async def price_loop() -> None:
    while True:
        try:
            await price_tick()
        except Exception as exc:  # noqa: BLE001 - тикер не должен умирать
            print(f"[pricing] tick failed: {exc!r}")
        await asyncio.sleep(config.TICK_SECONDS)
