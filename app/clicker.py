from __future__ import annotations

import time

from . import config


def power_cost(level: int) -> float:
    return round(level * 0.25, 2)


def auto_cost(level: int) -> int:
    return 5 * (level + 1)


async def ensure(db, user_id: int) -> dict:
    rows = await db.execute_fetchall("SELECT * FROM clickers WHERE user_id=?", (user_id,))
    if rows:
        return dict(rows[0])

    now = int(time.time())
    await db.execute(
        "INSERT INTO clickers(user_id, power, auto, last_tick) VALUES(?,?,?,?)",
        (user_id, 1, 0, now),
    )
    await db.commit()
    return {"user_id": user_id, "power": 1, "auto": 0, "last_tick": now}


async def accrue(db, row: dict) -> None:
    """Начисляет пассивный доход за время с прошлого запроса (не больше 8 часов)."""
    now = int(time.time())
    last = int(row.get("last_tick") or now)
    auto = int(row.get("auto") or 0)

    if auto > 0:
        elapsed = min(max(now - last, 0), config.AUTO_MAX_HOURS * 3600)
        if elapsed > 0:
            amount = auto * config.CLICK_REWARD * elapsed
            await db.execute(
                "UPDATE users SET balance=ROUND(balance+?, 6) WHERE id=?",
                (amount, row["user_id"]),
            )

    await db.execute("UPDATE clickers SET last_tick=? WHERE user_id=?", (now, row["user_id"]))
    await db.commit()


def state(row: dict, balance: float) -> dict:
    power = int(row.get("power") or 1)
    auto = int(row.get("auto") or 0)
    return {
        "power": power,
        "auto": auto,
        "click_reward": round(power * config.CLICK_REWARD, 6),
        "auto_rate": round(auto * config.CLICK_REWARD, 6),
        "power_cost": power_cost(power),
        "auto_cost": auto_cost(auto),
        "max_power": config.CLICK_MAX_POWER,
        "max_auto": config.CLICK_MAX_AUTO,
        "balance": balance,
    }
