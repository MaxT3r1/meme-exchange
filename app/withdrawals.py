from __future__ import annotations

import math

from . import config
from .db import get_db
from .money import from_micro, to_micro


async def create_withdrawal(user_id: int, stars: int) -> dict:
    """Списывает DROSS и создаёт заявку на ручную выплату звёзд."""
    if stars < config.WITHDRAW_MIN_STARS:
        raise ValueError(f"Минимум {config.WITHDRAW_MIN_STARS} ⭐")

    base = stars * config.WITHDRAW_RATE
    fee = math.ceil(base * config.WITHDRAW_FEE)
    total = base + fee
    total_micro = to_micro(total)

    async with get_db() as db:
        cursor = await db.execute(
            "UPDATE users SET balance=balance-? WHERE id=? AND balance>=?",
            (total_micro, user_id, total_micro),
        )
        if cursor.rowcount != 1:
            raise ValueError(f"Нужно {total} DROSS с комиссией")

        try:
            cursor = await db.execute(
                "INSERT INTO withdrawals(user_id, stars, dross, fee, status) VALUES(?,?,?,?,'pending')",
                (user_id, stars, total, fee),
            )
            withdrawal_id = cursor.lastrowid
            await db.commit()
        except Exception:  # noqa: BLE001 - сбой посреди операции
            if config.TURSO_URL:
                await db.execute(
                    "UPDATE users SET balance=balance+? WHERE id=?", (total_micro, user_id)
                )
                await db.commit()
            else:
                await db.rollback()
            raise
        rows = await db.execute_fetchall("SELECT balance FROM users WHERE id=?", (user_id,))

    return {
        "id": withdrawal_id,
        "stars": stars,
        "dross": total,
        "fee": fee,
        "balance": from_micro(rows[0]["balance"]),
    }


async def list_withdrawals(user_id: int, limit: int = 5) -> list[dict]:
    async with get_db() as db:
        rows = await db.execute_fetchall(
            "SELECT * FROM withdrawals WHERE user_id=? ORDER BY id DESC LIMIT ?",
            (user_id, limit),
        )
    return [dict(row) for row in rows]


async def set_status(withdrawal_id: int, status: str) -> dict | None:
    """Меняет статус заявки; при отказе возвращает DROSS на баланс."""
    async with get_db() as db:
        rows = await db.execute_fetchall("SELECT * FROM withdrawals WHERE id=?", (withdrawal_id,))
        if not rows:
            return None
        item = dict(rows[0])
        if item["status"] != "pending":
            return item

        cursor = await db.execute(
            "UPDATE withdrawals SET status=? WHERE id=? AND status='pending'",
            (status, withdrawal_id),
        )
        if cursor.rowcount != 1:
            return item
        if status == "rejected":
            await db.execute(
                "UPDATE users SET balance=balance+? WHERE id=?",
                (to_micro(item["dross"]), item["user_id"]),
            )
        await db.commit()

        users = await db.execute_fetchall("SELECT tg_id FROM users WHERE id=?", (item["user_id"],))
        item["tg_id"] = users[0]["tg_id"] if users else None
        item["status"] = status
        return item
