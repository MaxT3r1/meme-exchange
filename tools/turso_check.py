import asyncio
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import bot as botmod, currency, db as dbmod

TEST_TG = 999999999


async def table_names(db):
    rows = await db.execute_fetchall(
        "SELECT name FROM sqlite_master WHERE type IN ('table','trigger') ORDER BY name"
    )
    return [row["name"] for row in rows]


async def main() -> None:
    await dbmod.init_db()

    async with dbmod.get_db() as db:
        names = await table_names(db)
        required = {
            "users",
            "star_payments",
            "reports",
            "deleted_users",
            "withdrawal_notifications",
            "locked_holdings",
            "star_payment_dross",
            "migrate_micro_v1",
        }
        missing = required - set(names)
        if missing:
            raise RuntimeError(f"missing schema objects: {sorted(missing)}")
        for table, required_cols in {
            "users": {"paid_balance", "banned"},
            "memes": {"hidden"},
            "reports": {"status"},
            "cosmetics": {"price_dross"},
        }.items():
            cols = await db.execute_fetchall(f"PRAGMA table_info({table})")
            names = {row["name"] for row in cols}
            missing_cols = required_cols - names
            if missing_cols:
                raise RuntimeError(f"{table} missing columns: {sorted(missing_cols)}")

    await currency.ensure_user(TEST_TG, "turso_check", "Check")
    async with dbmod.get_db() as db:
        await db.execute(
            "UPDATE users SET balance=0, paid_balance=0 WHERE tg_id=?", (TEST_TG,)
        )
        await db.commit()
    charge = f"turso-check-{int(time.time())}"
    amount = 1_000_000  # 1 DROSS в микро

    first = await botmod.remember_payment(charge, TEST_TG, "dross", amount)
    second = await botmod.remember_payment(charge, TEST_TG, "dross", amount)

    async with dbmod.get_db() as db:
        rows = await db.execute_fetchall(
            "SELECT balance, paid_balance FROM users WHERE tg_id=?", (TEST_TG,)
        )
        await db.execute("DELETE FROM star_payments WHERE charge_id=?", (charge,))
        await db.execute("DELETE FROM users WHERE tg_id=?", (TEST_TG,))
        await db.commit()

    balance, paid = rows[0]["balance"], rows[0]["paid_balance"]
    result = {
        "schema_ok": True,
        "first_insert": first,
        "duplicate_insert": second,
        "balance_micro": balance,
        "paid_micro": paid,
    }
    print(json.dumps(result, ensure_ascii=False))
    if not first or second:
        raise RuntimeError("payment idempotency failed")
    if balance != amount or paid != amount:
        raise RuntimeError("dross trigger did not credit balance/paid once")
    print("TURSO CHECK OK")


if __name__ == "__main__":
    asyncio.run(main())
