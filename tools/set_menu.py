"""Ставит кнопку меню бота на актуальный адрес Mini App (для всех и для каждого игрока)."""
from __future__ import annotations

import json
import os
import sqlite3
import sys
import urllib.request
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")

token = os.getenv("BOT_TOKEN", "").strip()
url = (sys.argv[1] if len(sys.argv) > 1 else os.getenv("WEBAPP_URL", "")).strip()

if not token or not url:
    raise SystemExit("нет BOT_TOKEN или URL")


def post(method: str, payload: dict) -> dict:
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    return json.load(urllib.request.urlopen(request))


menu = {"type": "web_app", "text": "Мем-биржа", "web_app": {"url": url}}
post("setChatMenuButton", {"menu_button": menu})

db_path = ROOT / "data" / "app.db"
if db_path.exists():
    with sqlite3.connect(db_path) as db:
        for (tg_id,) in db.execute("SELECT tg_id FROM users WHERE tg_id > 1"):
            try:
                post("setChatMenuButton", {"chat_id": tg_id, "menu_button": menu})
            except Exception as exc:  # noqa: BLE001
                print(f"menu for {tg_id}: {exc}")

print(f"menu -> {url}")
