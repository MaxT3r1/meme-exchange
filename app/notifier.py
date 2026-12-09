from __future__ import annotations

import asyncio
import logging
import time

from . import config, payments
from .db import get_db

logger = logging.getLogger("meme.notifier")

BACKOFF = (30, 60, 120, 300, 900, 1800, 3600)
BATCH = 25
CONCURRENCY = 10
LOOP_SLEEP = 3


async def _send_failed_alert(withdrawal_id: int, stars: int, error: str) -> None:
    try:
        await payments.tg_call(
            "sendMessage",
            {
                "chat_id": config.OWNER_TG_ID,
                "text": (
                    f"⚠️ Не удалось отправить уведомление по заявке #{withdrawal_id} "
                    f"({stars} ⭐).\n{error[:200]}\n"
                    "Заявка в /withdrawals — проверь вручную."
                ),
            },
        )
    except Exception:  # noqa: BLE001
        logger.exception("failed to send notifier alert for withdrawal %s", withdrawal_id)


async def notify_loop() -> None:
    """Рассылает уведомления о заявках на вывод с ретраями и алертом при give-up."""
    while True:
        try:
            now = int(time.time())
            async with get_db() as db:
                rows = await db.execute_fetchall(
                    "SELECT w.*, u.tg_id, u.username, u.first_name,"
                    " n.attempts, n.status"
                    " FROM withdrawals w"
                    " JOIN users u ON u.id=w.user_id"
                    " JOIN withdrawal_notifications n ON n.withdrawal_id=w.id"
                    " WHERE w.status='pending' AND n.sent=0 AND n.next_at<=?"
                    " ORDER BY w.id LIMIT ?",
                    (now, BATCH),
                )

            semaphore = asyncio.Semaphore(CONCURRENCY)

            async def process(row) -> None:
                async with semaphore:
                    item = dict(row)
                    attempts = int(row["attempts"] or 0)
                    user = {
                        "tg_id": row["tg_id"],
                        "username": row["username"],
                        "first_name": row["first_name"],
                    }
                    try:
                        await payments.notify_withdrawal_owner(user, item)
                        async with get_db() as db:
                            await db.execute(
                                "UPDATE withdrawal_notifications"
                                " SET sent=1, status='sent', attempts=? WHERE withdrawal_id=?",
                                (attempts + 1, row["id"]),
                            )
                            await db.commit()
                        logger.info("withdrawal %s notification sent", row["id"])
                    except Exception as exc:  # noqa: BLE001
                        delay = BACKOFF[min(attempts, len(BACKOFF) - 1)]
                        give_up = attempts + 1 >= len(BACKOFF)
                        async with get_db() as db:
                            await db.execute(
                                "UPDATE withdrawal_notifications"
                                " SET attempts=?, next_at=?, sent=?, status=?, last_error=?"
                                " WHERE withdrawal_id=?",
                                (
                                    attempts + 1,
                                    int(time.time()) + delay,
                                    1 if give_up else 0,
                                    "failed" if give_up else "pending",
                                    str(exc)[:300],
                                    row["id"],
                                ),
                            )
                            await db.commit()
                        logger.warning(
                            "withdrawal %s notification failed (attempt %s): %s",
                            row["id"],
                            attempts + 1,
                            exc,
                        )
                        if give_up:
                            await _send_failed_alert(
                                row["id"], int(row["stars"]), str(exc)
                            )

            if rows:
                await asyncio.gather(*(process(row) for row in rows))
        except Exception:  # noqa: BLE001
            logger.exception("notifier loop error")

        await asyncio.sleep(LOOP_SLEEP)
