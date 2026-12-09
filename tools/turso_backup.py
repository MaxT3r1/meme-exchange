import asyncio
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db as dbmod


async def main() -> None:
    async with dbmod.get_db() as db:
        rows = await db.execute_fetchall(
            "SELECT name FROM sqlite_master WHERE type='table'"
            " AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
        tables = [row["name"] for row in rows]
        dump = {}
        for table in tables:
            dump[table] = await db.execute_fetchall(f"SELECT * FROM {table}")

    out = Path("backup")
    out.mkdir(exist_ok=True)
    path = out / f"meme-exchange-{time.strftime('%Y%m%d-%H%M%S')}.json"
    path.write_text(json.dumps(dump, ensure_ascii=False, default=str), encoding="utf-8")
    print(f"saved {path} tables={len(tables)}")


if __name__ == "__main__":
    asyncio.run(main())
