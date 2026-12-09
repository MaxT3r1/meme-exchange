from __future__ import annotations

import re
import time

from . import config
from .db import get_db
from .money import from_micro, money_operation, to_micro

TICKER_RE = re.compile(r"^[A-Z0-9]{3,6}$")

BAD_WORDS = (
    "хуй", "хуи", "пизд", "бля", "ебан", "ебат", "сука", "мудак", "долбо",
    "fuck", "shit", "bitch", "nigg", "cunt", "porn",
)


def clean_ticker(raw: str) -> str | None:
    ticker = (raw or "").strip().upper()
    return ticker if TICKER_RE.match(ticker) else None


def clean_title(raw: str) -> str | None:
    title = (raw or "").strip()
    if not (2 <= len(title) <= 24):
        return None
    low = title.lower()
    if any(word in low for word in BAD_WORDS):
        return None
    return title


async def finalize_draft(draft_id: int) -> int | None:
    """Вызывается после успешной оплаты Stars: создаёт мем-валюту и выдаёт долю автору."""
    async with get_db() as db:
        rows = await db.execute_fetchall("SELECT * FROM currency_drafts WHERE id=?", (draft_id,))
        if not rows:
            return None
        draft = dict(rows[0])

        if draft["status"] == "paid" and draft["meme_id"]:
            return draft["meme_id"]
        if draft["status"] != "pending":
            return draft["meme_id"]

        deposit = int(draft.get("deposit") or 0)
        if deposit <= 0:
            deposit = config.CREATE_STARS_CAP

        supply = config.CREATE_SUPPLY
        price = max(deposit / supply, config.MIN_PRICE)
        coins = min(supply, int(deposit / price))
        unlocked = max(1, int(coins * config.CREATOR_UNLOCKED_SHARE))
        locked = max(0, coins - unlocked)
        now = int(time.time())

        base_price = max(price, config.MIN_PRICE)
        slug = f"user-{draft_id}"
        emoji = draft["emoji"] or "🪙"

        await db.execute(
            "INSERT OR IGNORE INTO memes("
            "slug, title, emoji, theme, rarity, base_price, price, prev_price, supply, circulating, hype, creator_id, liquidity"
            ") VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (slug, draft["title"], emoji, "user", "custom", base_price, price, price, supply, 0, 0, draft["user_id"], deposit),
        )

        rows = await db.execute_fetchall("SELECT id FROM memes WHERE slug=?", (slug,))
        meme_id = rows[0]["id"]

        icon_data = draft.get("icon")
        if icon_data:
            await db.execute(
                "INSERT OR REPLACE INTO meme_icons(meme_id, mime, data) VALUES(?,?,?)",
                (meme_id, "image/webp", icon_data),
            )

        if unlocked > 0:
            await db.execute(
                "INSERT INTO holdings(user_id, meme_id, amount, avg_price) VALUES(?,?,?,?) "
                "ON CONFLICT(user_id, meme_id) DO UPDATE SET amount=holdings.amount+excluded.amount",
                (draft["user_id"], meme_id, unlocked, price),
            )
            await db.execute(
                "UPDATE memes SET circulating=circulating+? WHERE id=?", (unlocked, meme_id)
            )
        if locked > 0:
            await db.execute(
                "INSERT OR REPLACE INTO locked_holdings("
                " user_id, meme_id, total, released, start_ts, end_ts"
                ") VALUES(?,?,?,0,?,?)",
                (
                    draft["user_id"],
                    meme_id,
                    locked,
                    now,
                    now + max(1, config.VESTING_DAYS) * 86400,
                ),
            )

        await db.execute(
            "INSERT INTO price_history(meme_id, price, ts) VALUES(?,?,?)",
            (meme_id, price, int(time.time())),
        )
        await db.execute(
            "UPDATE currency_drafts SET status='paid', meme_id=? WHERE id=?", (meme_id, draft_id)
        )
        await db.commit()
        return meme_id


async def release_locked(db, user_id: int, meme_id: int | None = None) -> None:
    """Разблокирует долю автора по расписанию вестинга."""
    if meme_id is None:
        rows = await db.execute_fetchall(
            "SELECT * FROM locked_holdings WHERE user_id=?", (user_id,)
        )
    else:
        rows = await db.execute_fetchall(
            "SELECT * FROM locked_holdings WHERE user_id=? AND meme_id=?", (user_id, meme_id)
        )
    now = int(time.time())
    changed = False
    for row in rows:
        total = int(row["total"] or 0)
        released = int(row["released"] or 0)
        start = int(row["start_ts"] or 0)
        end = int(row["end_ts"] or 0)
        if total <= released or now <= start:
            continue
        if end <= start or now >= end:
            target = total
        else:
            target = int(total * (now - start) / (end - start))
        unlock = target - released
        if unlock <= 0:
            continue
        # Атомарно забираем ровно этот шаг разблокировки.
        cursor = await db.execute(
            "UPDATE locked_holdings SET released=released+?"
            " WHERE user_id=? AND meme_id=? AND released=?",
            (unlock, user_id, row["meme_id"], released),
        )
        if cursor.rowcount != 1:
            # Другой запрос уже разблокировал этот шаг.
            continue
        meta = await db.execute_fetchall(
            "SELECT base_price FROM memes WHERE id=?", (row["meme_id"],)
        )
        creation_price = float(meta[0]["base_price"]) if meta else 0.0
        await db.execute(
            "INSERT INTO holdings(user_id, meme_id, amount, avg_price) VALUES(?,?,?,?) "
            "ON CONFLICT(user_id, meme_id) DO UPDATE SET amount=holdings.amount+excluded.amount",
            (user_id, row["meme_id"], unlock, creation_price),
        )
        await db.execute(
            "UPDATE memes SET circulating=circulating+? WHERE id=?",
            (unlock, row["meme_id"]),
        )
        changed = True
    if changed:
        await db.commit()


@money_operation
async def ensure_user(tg_id: int, username: str | None = None, first_name: str | None = None) -> None:
    """Создаёт пользователя, не затирая уже сохранённые имя и username."""
    async with get_db() as db:
        rows = await db.execute_fetchall("SELECT id FROM users WHERE tg_id=?", (tg_id,))
        if rows:
            await db.execute(
                "UPDATE users SET username=COALESCE(?, username),"
                " first_name=COALESCE(?, first_name) WHERE id=?",
                (username, first_name, rows[0]["id"]),
            )
        else:
            await db.execute(
                "INSERT INTO users(tg_id, username, first_name, balance) VALUES(?,?,?,?)",
                (tg_id, username, first_name or "Трейдер", to_micro(config.START_BALANCE)),
            )
        await db.commit()


async def balance_dross(tg_id: int) -> float:
    async with get_db() as db:
        rows = await db.execute_fetchall("SELECT balance FROM users WHERE tg_id=?", (tg_id,))
    return from_micro(rows[0]["balance"]) if rows else 0.0


