"""Консистентный бэкап SQLite через backup API (безопасно при WAL).

Использование:
    python tools/sqlite_backup.py

Копирование одного файла app.db при включённом WAL может дать битую копию,
поэтому используем sqlite3.Connection.backup.
"""
import sqlite3
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import config  # noqa: E402


def main() -> None:
    if config.TURSO_URL:
        raise SystemExit("Для Turso используй tools/turso_backup.py")

    source = Path(config.DB_PATH)
    if not source.exists():
        raise SystemExit(f"database not found: {source}")

    out_dir = source.parent / "backups"
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"app-{time.strftime('%Y%m%d-%H%M%S')}.db"

    src = sqlite3.connect(source)
    dst = sqlite3.connect(target)
    try:
        with dst:
            src.backup(dst)
    finally:
        src.close()
        dst.close()

    check = sqlite3.connect(target)
    try:
        status = check.execute("PRAGMA integrity_check").fetchone()[0]
    finally:
        check.close()
    if status != "ok":
        raise SystemExit(f"backup integrity check failed: {status}")

    print(target)


if __name__ == "__main__":
    main()
