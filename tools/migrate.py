"""Применяет миграции к БД из окружения (SQLite или Turso).

Использование:
    python tools/migrate.py

Одноразово удаляет старые пользовательские валюты без вестинга
(см. app/db.py, миграция purge_old_user_memes_v1).
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.db import init_db  # noqa: E402


if __name__ == "__main__":
    asyncio.run(init_db())
    print("migrations applied")
