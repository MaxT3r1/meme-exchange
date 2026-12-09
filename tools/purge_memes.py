import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import get_db, init_db  # noqa: E402

TABLES = (
    "memes",
    "holdings",
    "price_history",
    "meme_icons",
    "locked_holdings",
    "trades",
    "reports",
    "currency_drafts",
)


async def main() -> None:
    if os.getenv("CONFIRM_PURGE") != "YES":
        raise SystemExit("Set CONFIRM_PURGE=YES to delete all currencies")

    await init_db()
    async with get_db() as db:
        before = {}
        for table in TABLES:
            rows = await db.execute_fetchall(f"SELECT COUNT(*) AS n FROM {table}")
            before[table] = rows[0]["n"]

        await db.execute("DELETE FROM reports")
        await db.execute("DELETE FROM trades")
        await db.execute("DELETE FROM price_history")
        await db.execute("DELETE FROM meme_icons")
        await db.execute("DELETE FROM locked_holdings")
        await db.execute("DELETE FROM holdings")
        await db.execute("DELETE FROM transfers WHERE kind='coin'")
        await db.execute("DELETE FROM currency_drafts")
        await db.execute("DELETE FROM memes")
        await db.commit()

        after = {}
        for table in TABLES:
            rows = await db.execute_fetchall(f"SELECT COUNT(*) AS n FROM {table}")
            after[table] = rows[0]["n"]

    print("before:", before)
    print("after:", after)
    if after["memes"] != 0:
        raise SystemExit("memes were not deleted")
    print("PURGE OK")


if __name__ == "__main__":
    asyncio.run(main())
