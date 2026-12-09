from __future__ import annotations

import base64
import logging
from contextlib import asynccontextmanager
from pathlib import Path

import aiohttp
import aiosqlite

from . import config

logger = logging.getLogger("meme.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    tg_id       INTEGER UNIQUE NOT NULL,
    username    TEXT,
    first_name  TEXT,
    balance     INTEGER NOT NULL DEFAULT 0,
    paid_balance INTEGER NOT NULL DEFAULT 0,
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
    base_price  REAL NOT NULL,
    price       REAL NOT NULL,
    prev_price  REAL NOT NULL,
    supply      INTEGER NOT NULL DEFAULT 1000,
    circulating INTEGER NOT NULL DEFAULT 0,
    hype        INTEGER NOT NULL DEFAULT 0,
    creator_id  INTEGER,
    liquidity   REAL NOT NULL DEFAULT 0,
    reserve_coins REAL NOT NULL DEFAULT 0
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
    price_stars INTEGER NOT NULL,
    price_dross INTEGER NOT NULL DEFAULT 0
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
    deposit     INTEGER NOT NULL DEFAULT 0,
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

CREATE TABLE IF NOT EXISTS meme_icons (
    meme_id     INTEGER PRIMARY KEY,
    mime        TEXT NOT NULL,
    data        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS transfers (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    from_user   INTEGER NOT NULL,
    to_user     INTEGER NOT NULL,
    kind        TEXT NOT NULL,
    meme_id     INTEGER,
    amount      REAL NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS deleted_users (
    tg_id       INTEGER PRIMARY KEY,
    deleted_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS reports (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    reporter_id INTEGER NOT NULL,
    meme_id     INTEGER NOT NULL,
    reason      TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'open',
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS purged_user_memes (
    meme_id     INTEGER PRIMARY KEY,
    slug        TEXT,
    title       TEXT,
    creator_id  INTEGER,
    deleted_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS locked_holdings (
    user_id     INTEGER NOT NULL,
    meme_id     INTEGER NOT NULL,
    total       INTEGER NOT NULL,
    released    INTEGER NOT NULL DEFAULT 0,
    start_ts    INTEGER NOT NULL,
    end_ts      INTEGER NOT NULL,
    PRIMARY KEY (user_id, meme_id)
);

CREATE TABLE IF NOT EXISTS withdrawal_notifications (
    withdrawal_id INTEGER PRIMARY KEY,
    attempts      INTEGER NOT NULL DEFAULT 0,
    next_at       INTEGER NOT NULL DEFAULT 0,
    sent          INTEGER NOT NULL DEFAULT 0,
    status        TEXT NOT NULL DEFAULT 'pending',
    last_error    TEXT
);

CREATE TABLE IF NOT EXISTS star_payments (
    charge_id   TEXT PRIMARY KEY,
    tg_id       INTEGER NOT NULL,
    kind        TEXT NOT NULL,
    amount      INTEGER NOT NULL,
    status      TEXT NOT NULL DEFAULT 'done',
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS clickers (
    user_id     INTEGER PRIMARY KEY,
    power       INTEGER NOT NULL DEFAULT 1,
    auto        INTEGER NOT NULL DEFAULT 0,
    last_tick   INTEGER NOT NULL DEFAULT 0,
    earned_today REAL NOT NULL DEFAULT 0,
    clicks_today INTEGER NOT NULL DEFAULT 0,
    day         TEXT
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
    ("theme-blood",   "Кровавый терминал", "Красная подсветка интерфейса", 150, 5000),
    ("theme-matrix",  "Матрица",           "Зелёные цифры на фоне",        150, 5000),
    ("frame-skull",   "Рамка черепа",      "Значок рядом с ником в топе",  100, 15000),
    ("title-whale",   "Титул «Кит»",       "Подпись под ником в топе",     200, 25000),
]


# ---------- Turso (libSQL over Hrana HTTP) ----------

def _encode(value):
    if value is None:
        return {"type": "null"}
    if isinstance(value, bool):
        return {"type": "integer", "value": "1" if value else "0"}
    if isinstance(value, int):
        return {"type": "integer", "value": str(value)}
    if isinstance(value, float):
        return {"type": "float", "value": value}
    if isinstance(value, bytes):
        return {"type": "blob", "base64": base64.b64encode(value).decode()}
    return {"type": "text", "value": str(value)}


def _decode(value):
    kind = value.get("type")
    if kind == "null":
        return None
    if kind == "integer":
        return int(value["value"])
    if kind == "float":
        return float(value["value"])
    if kind == "blob":
        return base64.b64decode(value["base64"])
    return value.get("value")


class _Cursor:
    def __init__(self, lastrowid: int = 0, rowcount: int = 0):
        self.lastrowid = lastrowid
        self.rowcount = rowcount


class TursoDB:
    def __init__(self, url: str, token: str):
        host = url.replace("libsql://", "").replace("wss://", "").replace("https://", "")
        self.endpoint = f"https://{host.rstrip('/')}/v2/pipeline"
        self.token = token
        self._session: aiohttp.ClientSession | None = None

    async def _post(self, sql: str, params) -> dict:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession()
        body = {
            "requests": [
                {"type": "execute", "stmt": {"sql": sql, "args": [_encode(v) for v in params]}}
            ]
        }
        async with self._session.post(
            self.endpoint,
            json=body,
            headers={"Authorization": f"Bearer {self.token}"},
            timeout=aiohttp.ClientTimeout(total=30),
        ) as response:
            status = response.status
            data = await response.json(content_type=None)

        if status != 200:
            raise RuntimeError(f"Turso HTTP {status}: {data}")

        result = data["results"][0]
        if result.get("type") != "ok":
            raise RuntimeError(f"Turso error: {result}")
        return result["response"]["result"]

    async def execute(self, sql: str, params=()) -> _Cursor:
        result = await self._post(sql, params)
        last = result.get("last_insert_rowid")
        affected = result.get("affected_row_count")
        return _Cursor(
            int(last) if last is not None else 0,
            int(affected) if affected is not None else 0,
        )

    async def execute_fetchall(self, sql: str, params=()) -> list[dict]:
        result = await self._post(sql, params)
        columns = [column["name"] for column in result.get("cols") or []]
        return [
            {columns[i]: _decode(value) for i, value in enumerate(raw)}
            for raw in result.get("rows") or []
        ]

    async def commit(self) -> None:
        return None

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()


# ---------- init ----------

async def _purge_user_meme(db, meme_id: int) -> None:
    """Удаляет пользовательскую валюту и все зависимые записи, сохраняя аудит."""
    await db.execute(
        "INSERT OR IGNORE INTO purged_user_memes(meme_id, slug, title, creator_id)"
        " SELECT id, slug, title, creator_id FROM memes WHERE id=?",
        (meme_id,),
    )
    for table in (
        "holdings",
        "trades",
        "price_history",
        "meme_icons",
        "locked_holdings",
        "reports",
    ):
        await db.execute(f"DELETE FROM {table} WHERE meme_id=?", (meme_id,))
    await db.execute("UPDATE transfers SET meme_id=NULL WHERE meme_id=?", (meme_id,))
    await db.execute(
        "UPDATE currency_drafts SET meme_id=NULL, status='removed' WHERE meme_id=?",
        (meme_id,),
    )
    await db.execute("DELETE FROM memes WHERE id=?", (meme_id,))


async def _prepare(db) -> None:
    for statement in (
        "ALTER TABLE memes ADD COLUMN supply INTEGER NOT NULL DEFAULT 1000",
        "ALTER TABLE memes ADD COLUMN creator_id INTEGER",
        "ALTER TABLE currency_drafts ADD COLUMN deposit INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE currency_drafts ADD COLUMN icon TEXT",
        "ALTER TABLE clickers ADD COLUMN earned_today REAL NOT NULL DEFAULT 0",
        "ALTER TABLE clickers ADD COLUMN clicks_today INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE clickers ADD COLUMN day TEXT",
        "ALTER TABLE star_payments ADD COLUMN status TEXT NOT NULL DEFAULT 'done'",
        "ALTER TABLE users ADD COLUMN paid_balance INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE users ADD COLUMN banned INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE withdrawal_notifications ADD COLUMN status TEXT NOT NULL DEFAULT 'pending'",
        "ALTER TABLE cosmetics ADD COLUMN price_dross INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE memes ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0",
        "ALTER TABLE memes ADD COLUMN liquidity REAL NOT NULL DEFAULT 0",
        "ALTER TABLE memes ADD COLUMN reserve_coins REAL NOT NULL DEFAULT 0",
    ):
        try:
            await db.execute(statement)
        except Exception:  # noqa: BLE001 - колонка уже есть
            pass

    # Для пользовательских валют circulating = все выпущенные монеты
    # (холдинги + заблокированные), а не только свободный float.
    await db.execute(
        "UPDATE memes SET circulating = MIN(supply,"
        " COALESCE((SELECT SUM(amount) FROM holdings h WHERE h.meme_id=memes.id),0)"
        " + COALESCE((SELECT SUM(total-released) FROM locked_holdings l"
        "   WHERE l.meme_id=memes.id),0))"
        " WHERE slug LIKE 'user-%'"
    )

    # Однократный перевод балансов из DROSS в целые микро-DROSS.
    # UPDATE выполняется триггером в той же транзакции, что и INSERT флага,
    # поэтому повторный запуск не удвоит балансы.
    await db.execute(
        "CREATE TABLE IF NOT EXISTS money_migrations(name TEXT PRIMARY KEY)"
    )
    await db.execute(
        "CREATE TRIGGER IF NOT EXISTS migrate_micro_v1 AFTER INSERT ON money_migrations"
        " WHEN NEW.name='micro_v1' BEGIN"
        " UPDATE users SET balance = CAST(ROUND(balance * 1000000) AS INTEGER);"
        " END"
    )
    try:
        await db.execute("INSERT INTO money_migrations(name) VALUES('micro_v1')")
    except Exception:  # noqa: BLE001 - миграция уже применена
        pass

    # Зачисление DROSS за Stars одним INSERT: отметка платежа и баланс
    # обновляются в одной транзакции, поэтому повторная доставка не удвоит сумму.
    await db.execute("DROP TRIGGER IF EXISTS star_payment_dross")
    await db.execute(
        "CREATE TRIGGER IF NOT EXISTS star_payment_dross AFTER INSERT ON star_payments"
        " WHEN NEW.kind='dross' AND NEW.status='done' BEGIN"
        " UPDATE users SET balance = balance + NEW.amount,"
        " paid_balance = paid_balance + NEW.amount WHERE tg_id = NEW.tg_id;"
        " END"
    )

    if config.SEED_MEMES:
        for slug, title, emoji, theme, rarity, base in SEED_MEMES:
            await db.execute(
                "INSERT OR IGNORE INTO memes(slug, title, emoji, theme, rarity, base_price, price, prev_price)"
                " VALUES(?,?,?,?,?,?,?,?)",
                (slug, title, emoji, theme, rarity, base, base, base),
            )

    for code, title, desc, stars, dross in SEED_COSMETICS:
        await db.execute(
            "INSERT OR IGNORE INTO cosmetics(code, title, description, price_stars, price_dross)"
            " VALUES(?,?,?,?,?)",
            (code, title, desc, stars, dross),
        )
        await db.execute(
            "UPDATE cosmetics SET price_dross=? WHERE code=?"
            " AND (price_dross IS NULL OR price_dross=0)",
            (dross, code),
        )

    # Одноразовые миграции данных.
    await db.execute("CREATE TABLE IF NOT EXISTS app_migrations(name TEXT PRIMARY KEY)")

    # Пользовательские валюты, созданные до появления резерва, получают
    # стартовую ликвидность, чтобы автор мог продавать свои монеты.
    applied = await db.execute_fetchall(
        "SELECT 1 FROM app_migrations WHERE name='user_liquidity_v1'"
    )
    if not applied:
        await db.execute(
            "UPDATE memes SET liquidity = ? WHERE slug LIKE 'user-%' AND liquidity < ?",
            (config.CREATE_STARS_CAP, config.CREATE_STARS_CAP),
        )
        await db.execute(
            "INSERT INTO app_migrations(name) VALUES('user_liquidity_v1')"
        )

    # Ликвидность: суммарный DROSS-резерв, из которого платятся продажи.
    # Ограничивает выплаты тем, что реально внесли покупатели + сид.
    applied = await db.execute_fetchall(
        "SELECT 1 FROM app_migrations WHERE name='init_liquidity_v1'"
    )
    if not applied:
        await db.execute(
            "UPDATE memes SET liquidity = CASE"
            " WHEN base_price * supply > 1000 THEN base_price * supply"
            " ELSE 1000 END"
        )
        await db.execute(
            "INSERT INTO app_migrations(name) VALUES('init_liquidity_v1')"
        )

    # AMM: фиксированный тираж, цена = DROSS-резерв / резерв монет.
    applied = await db.execute_fetchall(
        "SELECT 1 FROM app_migrations WHERE name='amm_v1'"
    )
    if not applied:
        rows = await db.execute_fetchall(
            "SELECT m.id, m.supply, m.liquidity, m.base_price, m.creator_id,"
            " COALESCE((SELECT SUM(amount) FROM holdings h WHERE h.meme_id=m.id),0) AS held,"
            " COALESCE((SELECT SUM(total-released) FROM locked_holdings l"
            "   WHERE l.meme_id=m.id),0) AS locked,"
            " COALESCE((SELECT amount FROM holdings h WHERE h.meme_id=m.id"
            "   AND h.user_id=m.creator_id),0) AS creator_held"
            " FROM memes m"
        )
        for row in rows:
            supply = float(row["supply"] or 0)
            held = float(row["held"] or 0)
            locked = float(row["locked"] or 0)
            reserve = max(0.0, supply - held - locked)
            creator_held = float(row["creator_held"] or 0)
            if reserve <= 0 and creator_held > 0:
                move = int(creator_held * 0.8)
                if move > 0:
                    await db.execute(
                        "UPDATE holdings SET amount=amount-? WHERE user_id=? AND meme_id=?",
                        (move, row["creator_id"], row["id"]),
                    )
                    reserve += move
            if reserve <= 0:
                reserve = max(1.0, round(supply * 0.8))
            liquidity = float(row["liquidity"] or 0)
            if liquidity <= 0:
                liquidity = max(1000.0, float(row["base_price"] or 0) * supply)
            price = liquidity / reserve
            await db.execute(
                "UPDATE memes SET reserve_coins=?, liquidity=?, circulating=?,"
                " price=?, prev_price=? WHERE id=?",
                (reserve, liquidity, supply, price, price, row["id"]),
            )
        await db.execute("INSERT INTO app_migrations(name) VALUES('amm_v1')")

    # v1: старые валюты без вестинга.
    applied = await db.execute_fetchall(
        "SELECT 1 FROM app_migrations WHERE name='purge_old_user_memes_v1'"
    )
    if not applied:
        old = await db.execute_fetchall(
            "SELECT m.id FROM memes m WHERE m.slug LIKE 'user-%'"
            " AND NOT EXISTS (SELECT 1 FROM locked_holdings l WHERE l.meme_id = m.id)"
        )
        for row in old:
            meme_id = row["id"] if not isinstance(row, tuple) else row[0]
            await _purge_user_meme(db, meme_id)
        await db.execute(
            "INSERT INTO app_migrations(name) VALUES('purge_old_user_memes_v1')"
        )
        if old:
            logger.info("purged %s old user-created memes (v1)", len(old))

    # v2: валюты, созданные по старой цене (base_price 0.001, cap 10k),
    # даже если у них уже была вестинг-строка. Новые (0.002) не трогаем.
    applied = await db.execute_fetchall(
        "SELECT 1 FROM app_migrations WHERE name='purge_old_user_memes_v2'"
    )
    if not applied:
        old = await db.execute_fetchall(
            "SELECT id FROM memes WHERE slug LIKE 'user-%' AND base_price < 0.0015"
        )
        for row in old:
            meme_id = row["id"] if not isinstance(row, tuple) else row[0]
            await _purge_user_meme(db, meme_id)
        await db.execute(
            "INSERT INTO app_migrations(name) VALUES('purge_old_user_memes_v2')"
        )
        if old:
            logger.info("purged %s legacy-price user memes (v2)", len(old))

    await db.execute(
        "INSERT INTO price_history(meme_id, price, ts) "
        "SELECT m.id, m.price, CAST(strftime('%s','now') AS INTEGER) FROM memes m "
        "WHERE NOT EXISTS (SELECT 1 FROM price_history h WHERE h.meme_id = m.id)"
    )
    await db.commit()


async def init_db() -> None:
    if config.TURSO_URL:
        async with get_db() as db:
            for statement in SCHEMA.split(";"):
                if statement.strip():
                    await db.execute(statement)
            await _prepare(db)
        return

    Path(config.DB_PATH).parent.mkdir(parents=True, exist_ok=True)
    async with aiosqlite.connect(config.DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        await db.executescript(SCHEMA)
        await _prepare(db)
        await db.commit()


@asynccontextmanager
async def get_db():
    if config.TURSO_URL:
        client = TursoDB(config.TURSO_URL, config.TURSO_TOKEN)
        try:
            yield client
        finally:
            await client.close()
        return

    db = await aiosqlite.connect(config.DB_PATH, timeout=30)
    db.row_factory = aiosqlite.Row
    await db.execute("PRAGMA journal_mode=WAL")
    await db.execute("PRAGMA busy_timeout=5000")
    await db.execute("PRAGMA synchronous=NORMAL")
    try:
        yield db
    finally:
        await db.close()
