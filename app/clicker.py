from __future__ import annotations

import time

from . import config
from .money import to_micro

_click_times: dict[int, list[float]] = {}


def check_click_rate(user_id: int) -> float:
    """Возвращает секунды ожидания, если клики слишком частые, иначе 0."""
    now = time.time()

    if len(_click_times) > 5000:
        cutoff = now - 60.0
        for uid in [u for u, stamps in _click_times.items() if not stamps or stamps[-1] < cutoff]:
            _click_times.pop(uid, None)

    times = [stamp for stamp in _click_times.get(user_id, []) if now - stamp < 60.0]

    if len(times) >= config.CLICK_MAX_PER_MINUTE:
        _click_times[user_id] = times
        return max(0.1, 60.0 - (now - times[0]))

    recent = [stamp for stamp in times if now - stamp < 1.0]
    if len(recent) >= config.CLICK_MAX_PER_SECOND:
        _click_times[user_id] = times
        return max(0.05, 1.0 - (now - recent[0]))

    times.append(now)
    _click_times[user_id] = times
    return 0.0


def power_cost(level: int) -> float:
    return round(level * 0.01, 2)


def auto_cost(level: int) -> int:
    return level + 1


def today() -> str:
    return time.strftime("%Y-%m-%d")


async def ensure(db, user_id: int) -> dict:
    rows = await db.execute_fetchall("SELECT * FROM clickers WHERE user_id=?", (user_id,))
    if rows:
        return dict(rows[0])

    now = int(time.time())
    await db.execute(
        "INSERT INTO clickers(user_id, power, auto, last_tick, earned_today, clicks_today, day)"
        " VALUES(?,?,?,?,?,?,?)",
        (user_id, 1, 0, now, 0, 0, today()),
    )
    await db.commit()
    return {
        "user_id": user_id,
        "power": 1,
        "auto": 0,
        "last_tick": now,
        "earned_today": 0,
        "clicks_today": 0,
        "day": today(),
    }


async def reset_daily(db, row: dict) -> None:
    current = today()
    if row.get("day") == current:
        return
    row["earned_today"] = 0
    row["clicks_today"] = 0
    row["day"] = current
    await db.execute(
        "UPDATE clickers SET earned_today=0, clicks_today=0, day=? WHERE user_id=?",
        (current, row["user_id"]),
    )
    await db.commit()


async def accrue(db, row: dict) -> None:
    """Начисляет пассивный доход за время с прошлого запроса (не больше 8 часов)."""
    now = int(time.time())
    last = int(row.get("last_tick") or 0)
    auto = int(row.get("auto") or 0)

    if auto > 0 and last > 0:
        elapsed = min(max(now - last, 0), config.AUTO_MAX_HOURS * 3600)
        if elapsed > 0:
            cursor = await db.execute(
                "UPDATE clickers SET last_tick=? WHERE user_id=? AND last_tick=?",
                (now, row["user_id"], last),
            )
            if cursor.rowcount == 1:
                amount_micro = to_micro(auto * config.CLICK_REWARD * elapsed)
                if amount_micro > 0:
                    await db.execute(
                        "UPDATE users SET balance=balance+? WHERE id=?",
                        (amount_micro, row["user_id"]),
                    )
                await db.commit()
                return

    await db.execute("UPDATE clickers SET last_tick=? WHERE user_id=?", (now, row["user_id"]))
    await db.commit()


def state(row: dict, balance: float) -> dict:
    power = int(row.get("power") or 1)
    auto = int(row.get("auto") or 0)
    clicks = int(row.get("clicks_today") or 0)
    return {
        "power": power,
        "auto": auto,
        "click_reward": round(power * config.CLICK_REWARD, 6),
        "auto_rate": round(auto * config.CLICK_REWARD, 6),
        "power_cost": power_cost(power),
        "auto_cost": auto_cost(auto),
        "max_power": config.CLICK_MAX_POWER,
        "max_auto": config.CLICK_MAX_AUTO,
        "daily_max": config.CLICK_MAX_PER_DAY,
        "clicks_today": clicks,
        "remaining_today": max(0, config.CLICK_MAX_PER_DAY - clicks),
        "balance": balance,
    }
