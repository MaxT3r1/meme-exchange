from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path

import aiosqlite

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    tg_id       INTEGER UNIQUE NOT NULL,
    username    TEXT,
    first_name  TEXT,
    balance     INTEGER NOT NULL DEFAULT 0,
    streak      INTEGER NOT NULL DEFAULT 0,
    last_claim  TEXT,
    xp          INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS memes (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    slug        TEXT UNIQUE NOT NULL,
    title       TEXT NOT NULL,
    emoji       TEXT NOT NULL,
    theme       TEXT NOT NULL,
    rarity      TEXT NOT NULL,
    base_price  INTEGER NOT NULL,
    price       REAL NOT NULL,
    prev_price  REAL NOT NULL,
    supply      INTEGER NOT NULL DEFAULT 1000,
    circulating INTEGER NOT NULL DEFAULT 0,
    hype        INTEGER NOT NULL DEFAULT 0,
    creator_id  INTEGER
);

CREATE TABLE IF NOT EXISTS holdings (
    user_id     INTEGER NOT NULL,
    meme_id     INTEGER NOT NULL,
    amount      INTEGER NOT NULL DEFAULT 0,
    avg_price   REAL NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, meme_id)
);

CREATE TABLE IF NOT EXISTS trades (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    meme_id     INTEGER NOT NULL,
    side        TEXT NOT NULL,
    amount      INTEGER NOT NULL,
    price       REAL NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS cosmetics (
    code        TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    description TEXT,
    price_stars INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS purchases (
    user_id     INTEGER NOT NULL,
    code        TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (user_id, code)
);

CREATE TABLE IF NOT EXISTS price_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    meme_id     INTEGER NOT NULL,
    price       REAL NOT NULL,
    ts          INTEGER NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_history_meme_ts ON price_history(meme_id, ts);
CREATE INDEX IF NOT EXISTS idx_history_ts ON price_history(ts);

CREATE TABLE IF NOT EXISTS currency_drafts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    ticker      TEXT NOT NULL,
    title       TEXT NOT NULL,
    emoji       TEXT NOT NULL DEFAULT '🪙',
    description TEXT,
    status      TEXT NOT NULL DEFAULT 'pending',
    meme_id     INTEGER,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS withdrawals (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    stars       INTEGER NOT NULL,
    dross       INTEGER NOT NULL,
    fee         INTEGER NOT NULL,
    status      TEXT NOT NULL DEFAULT 'pending',
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

# slug, title, emoji, theme, rarity, base_price
SEED_MEMES = [
    ("deadline",     "Дедлайн",           "💀", "tech",  "common",   120),
    ("prod-friday",  "Прод в пятницу",    "🔥", "tech",  "rare",     420),
    ("teamlead",     "Тимлид из 2010",    "🧔", "tech",  "uncommon", 260),
    ("anime-op",     "Аниме-опенинг",     "🌸", "anime", "common",   150),
    ("gacha-roll",   "Ролл за 10",        "🎲", "anime", "rare",     500),
    ("senpai",       "Сенпай",            "✨", "anime", "uncommon", 240),
    ("cat-bread",    "Кот с батоном",     "🐱", "memes", "common",    90),
    ("skeleton",     "Смеющийся скелет",  "☠️", "memes", "rare",     480),
    ("doge",         "Доги",              "🐕", "memes", "common",   110),
    ("crypto-hamster","Крипто-хомяк",     "🐹", "money", "rare",     450),
    ("sheikh",       "Шейх",              "🧕", "money", "uncommon", 300),
    ("red-candle",   "Свеча вниз",        "📉", "money", "common",   130),
    ("ranked-mate",  "Ранкед-тиммейт",    "🎮", "games", "common",   140),
    ("smurf",        "Смурф",             "🧙", "games", "uncommon", 280),
    ("nerf",         "Нерф",              "🔫", "games", "rare",     380),
]

SEED_COSMETICS = [
    ("theme-blood",   "Кровавый терминал", "Красная подсветка интерфейса", 150),
    ("theme-matrix",  "Матрица",           "Зелёные цифры на фоне",        150),
    ("frame-skull",   "Рамка черепа",      "Значок рядом с ником в топе",  100),
    ("title-whale",   "Титул «Кит»",       "Подпись под ником в топе",     200),
]


async def init_db() -> None:
    Path(config.DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(config.DB_PATH) as db:
        await db.executescript(SCHEMA)

        # миграция для баз, созданных до появления supply
        try:
            await db.execute("ALTER TABLE memes ADD COLUMN supply INTEGER NOT NULL DEFAULT 1000")
        except Exception:  # noqa: BLE001 - колонка уже есть
            pass

        try:
            await db.execute("ALTER TABLE memes ADD COLUMN creator_id INTEGER")
        except Exception:  # noqa: BLE001 - колонка уже есть
            pass

        await db.execute("CREATE TABLE IF NOT EXISTS currency_drafts ("
                         "id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL,"
                         "ticker TEXT NOT NULL, title TEXT NOT NULL, emoji TEXT NOT NULL DEFAULT '🪙',"
                         "description TEXT, status TEXT NOT NULL DEFAULT 'pending', meme_id INTEGER,"
                         "created_at TEXT NOT NULL DEFAULT (datetime('now')))")

        if config.SEED_MEMES:
            for slug, title, emoji, theme, rarity, base in SEED_MEMES:
                await db.execute(
                    "INSERT OR IGNORE INTO memes(slug, title, emoji, theme, rarity, base_price, price, prev_price)"
                    " VALUES(?,?,?,?,?,?,?,?)",
                    (slug, title, emoji, theme, rarity, base, base, base),
                )
        for code, title, desc, stars in SEED_COSMETICS:
            await db.execute(
                "INSERT OR IGNORE INTO cosmetics(code, title, description, price_stars) VALUES(?,?,?,?)",
                (code, title, desc, stars),
            )

        # стартовая точка для графиков у мемов без истории
        await db.execute(
            "INSERT INTO price_history(meme_id, price, ts) "
            "SELECT m.id, m.price, CAST(strftime('%s','now') AS INTEGER) FROM memes m "
            "WHERE NOT EXISTS (SELECT 1 FROM price_history h WHERE h.meme_id = m.id)"
        )
        await db.commit()


@asynccontextmanager
async def get_db():
    db = await aiosqlite.connect(config.DB_PATH)
    db.row_factory = aiosqlite.Row
    await db.execute("PRAGMA journal_mode=WAL")
    try:
        yield db
    finally:
        await db.close()
