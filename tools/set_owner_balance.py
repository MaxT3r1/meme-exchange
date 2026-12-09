import asyncio
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import get_db, init_db  # noqa: E402
from app.money import from_micro, to_micro  # noqa: E402


async def main() -> None:
    if os.getenv("CONFIRM_SET_BALANCE") != "YES":
        raise SystemExit("Set CONFIRM_SET_BALANCE=YES")

    owner = int(os.environ["OWNER_TG_ID"])
    amount = int(os.getenv("OWNER_BALANCE_DROSS", "10000"))
    paid_amount = int(os.getenv("OWNER_PAID_DROSS", "0"))
    micro = to_micro(amount)
    paid_micro = to_micro(paid_amount)

    await init_db()
    async with get_db() as db:
        rows = await db.execute_fetchall("SELECT id FROM users WHERE tg_id=?", (owner,))
        if rows:
            user_id = rows[0]["id"]
            # Отключаем пассивный доход, чтобы баланс не рос сам.
            await db.execute(
                "UPDATE clickers SET auto=0, last_tick=? WHERE user_id=?",
                (int(time.time()), user_id),
            )
            await db.execute(
                "UPDATE users SET balance=?, paid_balance=? WHERE tg_id=?",
                (micro, paid_micro, owner),
            )
        else:
            await db.execute(
                "INSERT INTO users(tg_id, first_name, balance, paid_balance)"
                " VALUES(?,?,?,?)",
                (owner, "Владелец", micro, paid_micro),
            )
        await db.commit()
        rows = await db.execute_fetchall(
            "SELECT balance, paid_balance FROM users WHERE tg_id=?", (owner,)
        )
    print(
        "owner balance:",
        from_micro(rows[0]["balance"]),
        "| paid:",
        from_micro(rows[0]["paid_balance"]),
    )


if __name__ == "__main__":
    asyncio.run(main())
