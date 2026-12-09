import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
WEBAPP_URL = os.getenv("WEBAPP_URL", "http://localhost:8000").rstrip("/")
DB_PATH = os.getenv("DB_PATH", str(BASE_DIR / "data" / "app.db"))
TURSO_URL = os.getenv("TURSO_URL", "").strip()
TURSO_TOKEN = os.getenv("TURSO_TOKEN", "").strip()
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8000"))
DEV_MODE = os.getenv("DEV_MODE", "0") == "1"

START_BALANCE = int(os.getenv("START_BALANCE", "1000"))
DAILY_BASE = int(os.getenv("DAILY_BASE", "100"))
DAILY_STEP = int(os.getenv("DAILY_STEP", "0"))
DAILY_MAX = int(os.getenv("DAILY_MAX", "100"))
HYPE_COST = int(os.getenv("HYPE_COST", "10"))
TICK_SECONDS = int(os.getenv("TICK_SECONDS", "30"))
PRICE_NOISE = float(os.getenv("PRICE_NOISE", "0.002"))
HISTORY_INTERVAL = int(os.getenv("HISTORY_INTERVAL", "30"))
MAX_PRICE_MULT = float(os.getenv("MAX_PRICE_MULT", "1000000"))
MIN_PRICE = float(os.getenv("MIN_PRICE", "0.0001"))
CLICK_REWARD = float(os.getenv("CLICK_REWARD", "0.001"))
CLICK_MAX_POWER = int(os.getenv("CLICK_MAX_POWER", "100"))
CLICK_MAX_AUTO = int(os.getenv("CLICK_MAX_AUTO", "10"))
AUTO_MAX_HOURS = int(os.getenv("AUTO_MAX_HOURS", "8"))
CLICK_MAX_PER_SECOND = int(os.getenv("CLICK_MAX_PER_SECOND", "8"))
CLICK_MAX_PER_MINUTE = int(os.getenv("CLICK_MAX_PER_MINUTE", "200"))
CLICK_MAX_PER_DAY = int(os.getenv("CLICK_MAX_PER_DAY", "10000"))

# Создание своей валюты
CURRENCY_STARS = int(os.getenv("CURRENCY_STARS", "99"))
_owner_tg_id = os.getenv("OWNER_TG_ID", "").strip()
if not _owner_tg_id:
    raise RuntimeError("OWNER_TG_ID не задан в окружении")
OWNER_TG_ID = int(_owner_tg_id)
SEED_MEMES = os.getenv("SEED_MEMES", "1") == "1"
DROSS_PER_STAR = int(os.getenv("DROSS_PER_STAR", "100"))
WITHDRAW_RATE = int(os.getenv("WITHDRAW_RATE", "150"))
SELL_FEE = float(os.getenv("SELL_FEE", "0.002"))
# Влияние сделки на цену: amount / (amount + TRADE_DEPTH), не больше MAX_TRADE_IMPACT.
# Так крупный дамп роняет цену почти в ноль, а мелкие покупки не пампят рынок.
TRADE_DEPTH = int(os.getenv("TRADE_DEPTH", "10000"))
MAX_TRADE_IMPACT = float(os.getenv("MAX_TRADE_IMPACT", "0.9"))
WITHDRAW_MIN_STARS = int(os.getenv("WITHDRAW_MIN_STARS", "100"))
# Вывод DROSS в звёзды отключён по умолчанию: Telegram не поддерживает
# прямые выплаты Stars пользователям, а конвертация в деньги повышает риск бана.
WITHDRAWALS_ENABLED = os.getenv("WITHDRAWALS_ENABLED", "0") == "1"
SUPPORT_CONTACT = os.getenv("SUPPORT_CONTACT", "@MaxT3r1").strip()
WITHDRAW_FEE = float(os.getenv("WITHDRAW_FEE", "0"))
CREATE_SUPPLY = int(os.getenv("CREATE_SUPPLY", "10000000"))
CREATE_STARS_CAP = int(os.getenv("CREATE_STARS_CAP", "20000"))
CREATOR_UNLOCKED_SHARE = float(os.getenv("CREATOR_UNLOCKED_SHARE", "0.2"))
VESTING_DAYS = int(os.getenv("VESTING_DAYS", "30"))

WEB_DIR = BASE_DIR / "web"
