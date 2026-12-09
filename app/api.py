from __future__ import annotations

import base64
import io
import logging
import time
from datetime import date, timedelta
from typing import Optional

import aiosqlite
from fastapi import Depends, FastAPI, Header, HTTPException, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image
from pydantic import BaseModel, Field

from . import auth, clicker, config, currency, payments, withdrawals
from .bot import bot_state
from .db import get_db
from .money import MICRO, from_micro, money_operation, to_micro
from .ratelimit import rate_limit

app = FastAPI(title="Meme Exchange")
logger = logging.getLogger("meme.api")


@app.exception_handler(Exception)
async def unhandled_error(request, exc):
    logger.exception("Unhandled error on %s", request.url.path)
    return JSONResponse(status_code=500, content={"detail": "Внутренняя ошибка"})

_candle_cache: dict[tuple[int, str], tuple[float, list[dict]]] = {}
CANDLE_TTL = 20


def _invalidate_candles(meme_id: int) -> None:
    for key in [k for k in _candle_cache if k[0] == meme_id]:
        _candle_cache.pop(key, None)


async def expire_stale_drafts(db, user: dict) -> None:
    """Отменяет незавершённые черновики старше 15 минут. DROSS за них не списывались."""
    rows = await db.execute_fetchall(
        "SELECT * FROM currency_drafts WHERE user_id=? AND status='pending'"
        " AND created_at < datetime('now','-15 minutes')",
        (user["id"],),
    )
    for row in rows:
        await db.execute("UPDATE currency_drafts SET status='cancelled' WHERE id=?", (row["id"],))
    if rows:
        await db.commit()


def prepare_icon(data_url: str) -> str | None:
    if not data_url:
        return None
    try:
        _, encoded = data_url.split(",", 1)
        raw = base64.b64decode(encoded)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail="Некорректная иконка") from exc

    if len(raw) > 2_000_000:
        raise HTTPException(status_code=400, detail="Иконка слишком большая")

    try:
        image = Image.open(io.BytesIO(raw)).convert("RGB")
        width, height = image.size
        side = min(width, height)
        image = image.crop(((width - side) // 2, (height - side) // 2, (width + side) // 2, (height + side) // 2))
        image = image.resize((512, 512), Image.LANCZOS)
        buffer = io.BytesIO()
        image.save(buffer, format="WEBP", quality=85, method=6)
        return base64.b64encode(buffer.getvalue()).decode()
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail="Не удалось обработать иконку") from exc


@app.middleware("http")
async def no_cache_static(request, call_next):
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static"):
        response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


# ---------- helpers ----------

def level_for(xp: int) -> int:
    return 1 + xp // 500


def xp_progress(xp: int) -> int:
    return xp % 500


async def get_or_create_user(db: aiosqlite.Connection, tg_id: int, username: str | None, first_name: str | None) -> dict:
    rows = await db.execute_fetchall("SELECT * FROM users WHERE tg_id=?", (tg_id,))
    if rows:
        user = dict(rows[0])
        if username != user["username"] or first_name != user["first_name"]:
            await db.execute(
                "UPDATE users SET username=COALESCE(?, username),"
                " first_name=COALESCE(?, first_name) WHERE id=?",
                (username, first_name, user["id"]),
            )
            await db.commit()
            user["username"] = username
            user["first_name"] = first_name
        return user

    await db.execute(
        "INSERT INTO users(tg_id, username, first_name, balance) VALUES(?,?,?,?)",
        (tg_id, username, first_name or "Трейдер", to_micro(config.START_BALANCE)),
    )
    await db.commit()
    rows = await db.execute_fetchall("SELECT * FROM users WHERE tg_id=?", (tg_id,))
    return dict(rows[0])


async def current_user(x_telegram_init_data: Optional[str] = Header(default=None, alias="X-Telegram-Init-Data")) -> dict:
    data = auth.validate_init_data(x_telegram_init_data or "")
    if data:
        tg_id = int(data["id"])
        username = data.get("username")
        first_name = data.get("first_name")
    elif config.DEV_MODE:
        tg_id, username, first_name = 1, "dev", "Тестер"
    else:
        raise HTTPException(status_code=401, detail="Открой приложение через Telegram")

    async with get_db() as db:
        deleted = await db.execute_fetchall(
            "SELECT 1 FROM deleted_users WHERE tg_id=?", (tg_id,)
        )
        if deleted:
            raise HTTPException(status_code=403, detail="Аккаунт удалён")
        user = await get_or_create_user(db, tg_id, username, first_name)
        rows = await db.execute_fetchall("SELECT banned FROM users WHERE id=?", (user["id"],))
        if rows and rows[0]["banned"]:
            raise HTTPException(status_code=403, detail="Аккаунт заблокирован")
        return user


def meme_payload(row: dict, owned: int = 0) -> dict:
    prev = row["prev_price"] or row["price"]
    change = (row["price"] - prev) / prev * 100 if prev else 0.0
    return {
        "id": row["id"],
        "title": row["title"],
        "emoji": row["emoji"],
        "theme": row["theme"],
        "rarity": row["rarity"],
        "price": round(row["price"], 6),
        "change": round(change, 2),
        "owned": owned,
        "circulating": row["circulating"],
        "hype": row["hype"],
        "has_icon": bool(row.get("has_icon")),
        "market_cap": round(row["price"] * row["circulating"], 6),
    }


class TradeIn(BaseModel):
    meme_id: int
    amount: int = Field(default=1, ge=1, le=1_000_000_000)


class MemeIn(BaseModel):
    meme_id: int


class WithdrawIn(BaseModel):
    stars: int = Field(ge=1, le=1_000_000)


class TransferIn(BaseModel):
    to: str = Field(min_length=1, max_length=64)
    amount: float = Field(gt=0, le=1_000_000_000)


class CoinTransferIn(BaseModel):
    to: str = Field(min_length=1, max_length=64)
    meme_id: int
    amount: int = Field(gt=0, le=1_000_000_000)


class CosmeticIn(BaseModel):
    code: str = Field(min_length=1, max_length=32)


class AdminBanIn(BaseModel):
    tg_id: int
    banned: bool = True


class AdminHideIn(BaseModel):
    hidden: bool = True


class CloseReportIn(BaseModel):
    hide_meme: bool = True


class ReportIn(BaseModel):
    meme_id: int
    reason: str = Field(min_length=3, max_length=200)


class DeleteAccountIn(BaseModel):
    confirm: bool = False


class TopupIn(BaseModel):
    dross: int = Field(ge=1000, le=100_000_000)
    terms: bool = False


class DraftIn(BaseModel):
    ticker: str
    title: str
    emoji: str = "🪙"
    description: str = ""
    deposit: int = 0
    icon: str = ""
    terms: bool = False


def parse_draft(data: DraftIn) -> tuple[str, str, str, str]:
    ticker = currency.clean_ticker(data.ticker)
    title = currency.clean_title(data.title)
    if not ticker:
        raise HTTPException(status_code=400, detail="Тикер: 3–6 латинских букв или цифр")
    if not title:
        raise HTTPException(status_code=400, detail="Название: 2–24 символа, без мата")
    emoji = (data.emoji or "🪙").strip()[:4] or "🪙"
    description = (data.description or "").strip()[:80]
    return ticker, title, emoji, description


# ---------- API ----------

@app.get("/api/me")
@money_operation
async def me(user: dict = Depends(current_user)) -> dict:
    async with get_db() as db:
        clicker_row = await clicker.ensure(db, user["id"])
        await clicker.accrue(db, clicker_row)
        rows = await db.execute_fetchall("SELECT * FROM users WHERE id=?", (user["id"],))
    user = dict(rows[0])

    today = date.today()
    last = date.fromisoformat(user["last_claim"]) if user["last_claim"] else None
    next_streak = user["streak"] + 1 if last == today - timedelta(days=1) else 1
    claim_amount = min(config.DAILY_BASE + (next_streak - 1) * config.DAILY_STEP, config.DAILY_MAX)
    return {
        "first_name": user["first_name"],
        "balance": from_micro(user["balance"]),
        "paid_balance": from_micro(user.get("paid_balance", 0)),
        "streak": user["streak"],
        "level": level_for(user["xp"]),
        "xp": user["xp"],
        "xp_progress": xp_progress(user["xp"]),
        "can_claim": last != today,
        "claim_amount": claim_amount,
        "hype_cost": config.HYPE_COST,
        "currency_stars": config.CURRENCY_STARS,
        "create_cap": config.CREATE_STARS_CAP,
        "create_price": round(config.CREATE_STARS_CAP / config.CREATE_SUPPLY, 6),
        "create_unlocked": config.CREATOR_UNLOCKED_SHARE,
        "vesting_days": config.VESTING_DAYS,
        "dross_per_star": config.DROSS_PER_STAR,
        "withdraw_rate": config.WITHDRAW_RATE,
        "withdrawals_enabled": config.WITHDRAWALS_ENABLED,
        "support_contact": config.SUPPORT_CONTACT,
        "sell_fee": config.SELL_FEE,
        "withdraw_min_stars": config.WITHDRAW_MIN_STARS,
        "withdraw_fee": config.WITHDRAW_FEE,
        "owner_free": user["tg_id"] == config.OWNER_TG_ID,
        "unlimited": False,
        "click_reward": config.CLICK_REWARD,
        "trade_depth": config.TRADE_DEPTH,
        "max_trade_impact": config.MAX_TRADE_IMPACT,
        "min_price": config.MIN_PRICE,
    }


@app.post("/api/claim")
@rate_limit("claim", 5)
@money_operation
async def claim(user: dict = Depends(current_user)) -> dict:
    today = date.today()
    async with get_db() as db:
        rows = await db.execute_fetchall("SELECT * FROM users WHERE id=?", (user["id"],))
        u = dict(rows[0])
        last = date.fromisoformat(u["last_claim"]) if u["last_claim"] else None
        if last == today:
            raise HTTPException(status_code=400, detail="Сегодня уже получено")

        streak = u["streak"] + 1 if last == today - timedelta(days=1) else 1
        amount = min(config.DAILY_BASE + (streak - 1) * config.DAILY_STEP, config.DAILY_MAX)
        cursor = await db.execute(
            "UPDATE users SET balance=balance+?, streak=?, last_claim=?"
            " WHERE id=? AND (last_claim IS NULL OR last_claim<>?)",
            (to_micro(amount), streak, today.isoformat(), u["id"], today.isoformat()),
        )
        if cursor.rowcount != 1:
            raise HTTPException(status_code=400, detail="Сегодня уже получено")
        await db.commit()
    return {"ok": True, "amount": amount, "streak": streak}


@app.get("/api/market")
async def market(user: dict = Depends(current_user)) -> dict:
    async with get_db() as db:
        rows = await db.execute_fetchall(
            "SELECT m.*, COALESCE(h.amount, 0) AS owned,"
            " EXISTS(SELECT 1 FROM meme_icons i WHERE i.meme_id = m.id) AS has_icon "
            "FROM memes m LEFT JOIN holdings h ON h.meme_id = m.id AND h.user_id = ? "
            "WHERE COALESCE(m.hidden, 0) = 0 "
            "ORDER BY m.theme, m.base_price",
            (user["id"],),
        )
    payloads = [meme_payload(dict(r), r["owned"]) for r in rows]
    trending = sorted([item for item in payloads if item["hype"] > 0], key=lambda item: item["hype"], reverse=True)[:3]
    return {
        "memes": payloads,
        "market_cap": round(sum(r["price"] * r["circulating"] for r in rows), 6),
        "trending": trending,
    }


@app.get("/api/meme/{meme_id}")
@money_operation
async def meme_detail(meme_id: int, period: str = "1d", user: dict = Depends(current_user)) -> dict:
    spans = {"1m": 60, "1h": 3600, "1d": 86400, "1w": 7 * 86400, "1M": 30 * 86400}
    seconds = spans.get(period, 86400)
    now = int(time.time())
    bucket = max(1, seconds // 60)

    cache_key = (meme_id, period)
    cached = _candle_cache.get(cache_key)
    if cached is not None and time.time() - cached[0] < CANDLE_TTL:
        slots_rows = cached[1]
    else:
        async with get_db() as db:
            slots_rows = await db.execute_fetchall(
                "WITH annotated AS ("
                " SELECT (ts / ?) * ? AS slot, price,"
                " FIRST_VALUE(price) OVER (PARTITION BY (ts / ?) ORDER BY ts, price) AS o,"
                " LAST_VALUE(price) OVER (PARTITION BY (ts / ?) ORDER BY ts, price"
                "  ROWS BETWEEN UNBOUNDED PRECEDING AND UNBOUNDED FOLLOWING) AS c,"
                " MIN(price) OVER (PARTITION BY (ts / ?)) AS l,"
                " MAX(price) OVER (PARTITION BY (ts / ?)) AS h"
                " FROM price_history WHERE meme_id = ? AND ts >= ?"
                ") SELECT slot, o, h, l, c FROM annotated GROUP BY slot ORDER BY slot",
                (bucket, bucket, bucket, bucket, bucket, bucket, meme_id, now - seconds),
            )
        slots_rows = [dict(row) for row in slots_rows]
        _candle_cache[cache_key] = (time.time(), slots_rows)

    async with get_db() as db:
        rows = await db.execute_fetchall("SELECT * FROM memes WHERE id=?", (meme_id,))
        if not rows:
            raise HTTPException(status_code=404, detail="Мем не найден")
        meme = dict(rows[0])
        await currency.release_locked(db, user["id"], meme_id)
        holdings = await db.execute_fetchall(
            "SELECT amount FROM holdings WHERE user_id=? AND meme_id=?", (user["id"], meme_id)
        )
        locked_rows = await db.execute_fetchall(
            "SELECT total, released, end_ts FROM locked_holdings"
            " WHERE user_id=? AND meme_id=?",
            (user["id"], meme_id),
        )
        owned = holdings[0]["amount"] if holdings else 0
        if meme.get("hidden") and user["tg_id"] != config.OWNER_TG_ID and owned <= 0:
            raise HTTPException(status_code=404, detail="Мем не найден")
        icons = await db.execute_fetchall("SELECT 1 AS has_icon FROM meme_icons WHERE meme_id=?", (meme_id,))

    candles = []
    if slots_rows:
        by_slot = {int(row["slot"]): row for row in slots_rows}
        start_slot = ((now - seconds) // bucket) * bucket
        end_slot = (now // bucket) * bucket
        last_close = float(next(iter(by_slot.values()))["o"])
        slot = start_slot
        while slot <= end_slot:
            item = by_slot.get(slot)
            if item is not None:
                open_price = float(item["o"])
                close = float(item["c"])
                high = float(item["h"])
                low = float(item["l"])
                if last_close is not None:
                    open_price = last_close
                    high = max(high, open_price)
                    low = min(low, open_price)
                last_close = close
                candles.append({
                    "t": slot,
                    "o": round(open_price, 6),
                    "h": round(high, 6),
                    "l": round(low, 6),
                    "c": round(close, 6),
                })
            elif last_close is not None:
                candles.append({"t": slot, "o": last_close, "h": last_close, "l": last_close, "c": last_close})
            slot += bucket

    prev = meme["prev_price"] or meme["price"]
    change = (meme["price"] - prev) / prev * 100 if prev else 0.0
    owned = holdings[0]["amount"] if holdings else 0

    return {
        "id": meme["id"],
        "title": meme["title"],
        "emoji": meme["emoji"],
        "theme": meme["theme"],
        "rarity": meme["rarity"],
        "price": round(meme["price"], 6),
        "change": round(change, 2),
        "hidden": bool(meme.get("hidden")),
        "locked": max(
            0,
            (locked_rows[0]["total"] - locked_rows[0]["released"]) if locked_rows else 0,
        ),
        "unlock_at": locked_rows[0]["end_ts"] if locked_rows else None,
        "supply": meme["supply"],
        "circulating": meme["circulating"],
        "market_cap": round(meme["price"] * meme["circulating"], 6),
        "owned": owned,
        "value": round(owned * meme["price"], 6),
        "hype": meme["hype"],
        "has_icon": bool(icons),
        "candles": candles,
        "period": period,
    }


@app.get("/api/clicker")
@money_operation
async def clicker_state(user: dict = Depends(current_user)) -> dict:
    async with get_db() as db:
        row = await clicker.ensure(db, user["id"])
        await clicker.accrue(db, row)
        row = await clicker.ensure(db, user["id"])
        await clicker.reset_daily(db, row)
        row = await clicker.ensure(db, user["id"])
        rows = await db.execute_fetchall("SELECT balance FROM users WHERE id=?", (user["id"],))
    return clicker.state(row, from_micro(rows[0]["balance"]))


@app.post("/api/click")
@money_operation
async def click(user: dict = Depends(current_user)) -> dict:
    wait = clicker.check_click_rate(user["id"])
    if wait > 0:
        raise HTTPException(
            status_code=429,
            detail=f"Слишком быстро. Подожди {wait:.1f} с",
            headers={"Retry-After": str(int(wait) + 1)},
        )

    async with get_db() as db:
        row = await clicker.ensure(db, user["id"])
        await clicker.accrue(db, row)
        row = await clicker.ensure(db, user["id"])
        await clicker.reset_daily(db, row)
        row = await clicker.ensure(db, user["id"])

        remaining = max(0, config.CLICK_MAX_PER_DAY - int(row.get("clicks_today") or 0))
        if remaining <= 0:
            raise HTTPException(status_code=429, detail="Дневной лимит кликов исчерпан")

        reward = round(int(row["power"]) * config.CLICK_REWARD, 6)
        cursor = await db.execute(
            "UPDATE clickers SET earned_today=ROUND(earned_today+?, 6), clicks_today=clicks_today+1"
            " WHERE user_id=? AND clicks_today<?",
            (reward, user["id"], config.CLICK_MAX_PER_DAY),
        )
        if cursor.rowcount != 1:
            raise HTTPException(status_code=429, detail="Дневной лимит кликов исчерпан")
        await db.execute(
            "UPDATE users SET balance=balance+? WHERE id=?",
            (to_micro(reward), user["id"]),
        )
        await db.commit()
        rows = await db.execute_fetchall("SELECT balance FROM users WHERE id=?", (user["id"],))

    return {
        "ok": True,
        "reward": reward,
        "balance": from_micro(rows[0]["balance"]),
        "remaining_today": remaining - 1,
    }


class UpgradeIn(BaseModel):
    kind: str


@app.post("/api/clicker/upgrade")
@rate_limit("upgrade", 20)
@money_operation
async def clicker_upgrade(data: UpgradeIn, user: dict = Depends(current_user)) -> dict:
    async with get_db() as db:
        row = await clicker.ensure(db, user["id"])
        await clicker.accrue(db, row)
        row = await clicker.ensure(db, user["id"])
        rows = await db.execute_fetchall("SELECT balance FROM users WHERE id=?", (user["id"],))
        balance = rows[0]["balance"]

        if data.kind == "power":
            if int(row["power"]) >= config.CLICK_MAX_POWER:
                raise HTTPException(status_code=400, detail="Максимальный уровень")
            cost = clicker.power_cost(int(row["power"]))
            cost_micro = to_micro(cost)
            if balance < cost_micro:
                raise HTTPException(status_code=400, detail=f"Нужно {cost} DROSS")
            cursor = await db.execute(
                "UPDATE users SET balance=balance-?,"
                " paid_balance=paid_balance-MIN(paid_balance, ?)"
                " WHERE id=? AND balance>=?",
                (cost_micro, cost_micro, user["id"], cost_micro),
            )
            if cursor.rowcount != 1:
                raise HTTPException(status_code=400, detail=f"Нужно {cost} DROSS")
            cursor = await db.execute(
                "UPDATE clickers SET power=power+1 WHERE user_id=? AND power<?",
                (user["id"], config.CLICK_MAX_POWER),
            )
            if cursor.rowcount != 1:
                await db.execute(
                    "UPDATE users SET balance=balance+? WHERE id=?", (cost_micro, user["id"])
                )
                raise HTTPException(status_code=400, detail="Максимальный уровень")
        elif data.kind == "auto":
            if int(row["auto"]) >= config.CLICK_MAX_AUTO:
                raise HTTPException(status_code=400, detail="Максимальный уровень")
            cost = clicker.auto_cost(int(row["auto"]))
            cost_micro = to_micro(cost)
            if balance < cost_micro:
                raise HTTPException(status_code=400, detail=f"Нужно {cost} DROSS")
            cursor = await db.execute(
                "UPDATE users SET balance=balance-?,"
                " paid_balance=paid_balance-MIN(paid_balance, ?)"
                " WHERE id=? AND balance>=?",
                (cost_micro, cost_micro, user["id"], cost_micro),
            )
            if cursor.rowcount != 1:
                raise HTTPException(status_code=400, detail=f"Нужно {cost} DROSS")
            cursor = await db.execute(
                "UPDATE clickers SET auto=auto+1 WHERE user_id=? AND auto<?",
                (user["id"], config.CLICK_MAX_AUTO),
            )
            if cursor.rowcount != 1:
                await db.execute(
                    "UPDATE users SET balance=balance+? WHERE id=?", (cost_micro, user["id"])
                )
                raise HTTPException(status_code=400, detail="Максимальный уровень")
        else:
            raise HTTPException(status_code=400, detail="Неизвестное улучшение")

        await db.commit()
        row = await clicker.ensure(db, user["id"])
        rows = await db.execute_fetchall("SELECT balance FROM users WHERE id=?", (user["id"],))

    return clicker.state(row, from_micro(rows[0]["balance"]))


@app.get("/api/meme/{meme_id}/icon")
async def meme_icon(meme_id: int) -> Response:
    async with get_db() as db:
        rows = await db.execute_fetchall(
            "SELECT mime, data FROM meme_icons WHERE meme_id=?", (meme_id,)
        )
    if not rows:
        raise HTTPException(status_code=404, detail="Иконка не найдена")

    return Response(
        content=base64.b64decode(rows[0]["data"]),
        media_type=rows[0]["mime"],
        headers={"Cache-Control": "public, max-age=86400"},
    )


@app.post("/api/buy")
@rate_limit("buy", 200)
@money_operation
async def buy(data: TradeIn, user: dict = Depends(current_user)) -> dict:
    async with get_db() as db:
        rows = await db.execute_fetchall("SELECT * FROM memes WHERE id=?", (data.meme_id,))
        if not rows:
            raise HTTPException(status_code=404, detail="Мем не найден")
        meme = dict(rows[0])
        if meme.get("hidden") and user["tg_id"] != config.OWNER_TG_ID:
            raise HTTPException(status_code=404, detail="Мем не найден")

        rows = await db.execute_fetchall("SELECT * FROM users WHERE id=?", (user["id"],))
        u = dict(rows[0])
        unlimited = False

        remaining = max(0, int(meme["supply"]) - int(meme["circulating"]))
        if remaining <= 0:
            raise HTTPException(
                status_code=400,
                detail="Тираж закончился: все монеты уже в обороте",
            )
        if data.amount > remaining:
            raise HTTPException(
                status_code=400,
                detail=f"Тираж закончился: можно купить не больше {remaining}",
            )

        old_price = meme["price"]
        impact = min(
            data.amount / (data.amount + config.TRADE_DEPTH),
            config.MAX_TRADE_IMPACT,
        )
        new_price = min(
            old_price * (1 + impact),
            meme["base_price"] * config.MAX_PRICE_MULT,
        )
        fill = (old_price + new_price) / 2
        cost = round(fill * data.amount, 6)
        cost_micro = to_micro(cost)
        liquidity_add = 0 if unlimited else cost

        if unlimited:
            await db.execute("UPDATE users SET xp=xp+? WHERE id=?", (data.amount * 10, u["id"]))
        else:
            cursor = await db.execute(
                "UPDATE users SET balance=balance-?,"
                " paid_balance=paid_balance-MIN(paid_balance, ?), xp=xp+?"
                " WHERE id=? AND balance>=?",
                (cost_micro, cost_micro, data.amount * 10, u["id"], cost_micro),
            )
            if cursor.rowcount != 1:
                raise HTTPException(status_code=400, detail="Не хватает DROSS")
        try:
            await db.execute(
                "INSERT INTO holdings(user_id, meme_id, amount, avg_price) VALUES(?,?,?,?) "
                "ON CONFLICT(user_id, meme_id) DO UPDATE SET "
                "avg_price=(holdings.avg_price*holdings.amount + excluded.avg_price*excluded.amount)/(holdings.amount+excluded.amount), "
                "amount=holdings.amount+excluded.amount",
                (u["id"], meme["id"], data.amount, fill),
            )
            await db.execute(
                "UPDATE memes SET price=?, circulating=circulating+?, liquidity=liquidity+? WHERE id=?",
                (new_price, data.amount, liquidity_add, meme["id"]),
            )
            await db.execute(
                "INSERT INTO price_history(meme_id, price, ts) VALUES(?,?,?)",
                (meme["id"], new_price, int(time.time())),
            )
            await db.execute(
                "INSERT INTO trades(user_id, meme_id, side, amount, price) VALUES(?,?,?,?,?)",
                (u["id"], meme["id"], "buy", data.amount, fill),
            )
            await db.commit()
        except Exception:  # noqa: BLE001 - сбой посреди операции
            if config.TURSO_URL:
                if not unlimited:
                    await db.execute(
                        "UPDATE users SET balance=balance+?, xp=MAX(0, xp-?) WHERE id=?",
                        (cost_micro, data.amount * 10, u["id"]),
                    )
                    await db.commit()
            else:
                await db.rollback()
            raise
        rows = await db.execute_fetchall("SELECT balance FROM users WHERE id=?", (u["id"],))

    _invalidate_candles(meme["id"])
    return {
        "ok": True,
        "cost": cost,
        "balance": from_micro(rows[0]["balance"]),
        "price": round(new_price, 6),
    }


@app.post("/api/sell")
@rate_limit("sell", 200)
@money_operation
async def sell(data: TradeIn, user: dict = Depends(current_user)) -> dict:
    async with get_db() as db:
        rows = await db.execute_fetchall("SELECT * FROM memes WHERE id=?", (data.meme_id,))
        if not rows:
            raise HTTPException(status_code=404, detail="Мем не найден")
        meme = dict(rows[0])
        await currency.release_locked(db, user["id"], data.meme_id)

        rows = await db.execute_fetchall(
            "SELECT * FROM holdings WHERE user_id=? AND meme_id=?", (user["id"], data.meme_id)
        )
        if not rows:
            raise HTTPException(status_code=400, detail="У тебя нет этого мема")
        holding = dict(rows[0])
        if holding["amount"] < data.amount:
            raise HTTPException(status_code=400, detail="Недостаточно мемов")

        old_price = meme["price"]
        impact = min(
            data.amount / (data.amount + config.TRADE_DEPTH),
            config.MAX_TRADE_IMPACT,
        )
        new_price = max(old_price * (1 - impact), config.MIN_PRICE)
        fill = (old_price + new_price) / 2
        gross = fill * data.amount
        fee = round(gross * config.SELL_FEE, 6)
        revenue = round(gross - fee, 6)
        fee_micro = to_micro(fee)
        revenue_micro = to_micro(revenue)

        available = float(meme.get("liquidity") or 0)
        if gross > available + 1e-9:
            raise HTTPException(
                status_code=400,
                detail="Недостаточно ликвидности для такого объёма — продай меньше",
            )

        left = holding["amount"] - data.amount

        if left == 0:
            cursor = await db.execute(
                "DELETE FROM holdings WHERE user_id=? AND meme_id=? AND amount=?",
                (user["id"], meme["id"], data.amount),
            )
        else:
            cursor = await db.execute(
                "UPDATE holdings SET amount=amount-? WHERE user_id=? AND meme_id=? AND amount>=?",
                (data.amount, user["id"], meme["id"], data.amount),
            )
        if cursor.rowcount != 1:
            raise HTTPException(status_code=400, detail="Недостаточно мемов")

        paid = False
        try:
            if fee_micro > 0:
                owners = await db.execute_fetchall("SELECT id FROM users WHERE tg_id=?", (config.OWNER_TG_ID,))
                if owners:
                    await db.execute("UPDATE users SET balance=balance+? WHERE id=?", (fee_micro, owners[0]["id"]))
                else:
                    await db.execute(
                        "INSERT INTO users(tg_id, username, first_name, balance) VALUES(?,?,?,?)",
                        (config.OWNER_TG_ID, None, "Владелец", to_micro(config.START_BALANCE) + fee_micro),
                    )
            await db.execute(
                "UPDATE memes SET price=?, circulating=MAX(0, circulating-?),"
                " liquidity=MAX(0, liquidity-?) WHERE id=?",
                (new_price, data.amount, gross, meme["id"]),
            )
            await db.execute(
                "INSERT INTO price_history(meme_id, price, ts) VALUES(?,?,?)",
                (meme["id"], new_price, int(time.time())),
            )
            await db.execute(
                "INSERT INTO trades(user_id, meme_id, side, amount, price) VALUES(?,?,?,?,?)",
                (user["id"], meme["id"], "sell", data.amount, fill),
            )
            await db.execute(
                "UPDATE users SET balance=balance+?, xp=xp+? WHERE id=?",
                (revenue_micro, data.amount * 5, user["id"]),
            )
            paid = True
            await db.commit()
        except Exception:  # noqa: BLE001 - сбой посреди операции
            if config.TURSO_URL:
                if not paid:
                    await db.execute(
                        "INSERT INTO holdings(user_id, meme_id, amount, avg_price) VALUES(?,?,?,?) "
                        "ON CONFLICT(user_id, meme_id) DO UPDATE SET amount=holdings.amount+excluded.amount",
                        (user["id"], meme["id"], data.amount, holding["avg_price"]),
                    )
                    await db.commit()
            else:
                await db.rollback()
            raise

    _invalidate_candles(meme["id"])
    return {"ok": True, "revenue": revenue, "fee": fee, "price": round(new_price, 6)}


class HypeIn(BaseModel):
    meme_id: int
    amount: int = Field(default=1, ge=1, le=1_000_000)


@app.post("/api/hype")
@rate_limit("hype", 30)
@money_operation
async def hype(data: HypeIn, user: dict = Depends(current_user)) -> dict:
    async with get_db() as db:
        rows = await db.execute_fetchall("SELECT * FROM memes WHERE id=?", (data.meme_id,))
        if not rows:
            raise HTTPException(status_code=404, detail="Мем не найден")
        meme = dict(rows[0])

        rows = await db.execute_fetchall("SELECT * FROM users WHERE id=?", (user["id"],))
        u = dict(rows[0])
        unlimited = False

        cost = config.HYPE_COST * data.amount
        cost_micro = to_micro(cost)
        if not unlimited and u["balance"] < cost_micro:
            raise HTTPException(status_code=400, detail="Не хватает DROSS на хайп")

        if unlimited:
            await db.execute("UPDATE users SET xp=xp+? WHERE id=?", (data.amount * 5, u["id"]))
        else:
            cursor = await db.execute(
                "UPDATE users SET balance=balance-?,"
                " paid_balance=paid_balance-MIN(paid_balance, ?), xp=xp+?"
                " WHERE id=? AND balance>=?",
                (cost_micro, cost_micro, data.amount * 5, u["id"], cost_micro),
            )
            if cursor.rowcount != 1:
                raise HTTPException(status_code=400, detail="Не хватает DROSS на хайп")
        try:
            await db.execute("UPDATE memes SET hype=hype+? WHERE id=?", (data.amount, meme["id"]))
            await db.commit()
        except Exception:  # noqa: BLE001 - сбой посреди операции
            if config.TURSO_URL:
                if not unlimited:
                    await db.execute(
                        "UPDATE users SET balance=balance+?, xp=MAX(0, xp-?) WHERE id=?",
                        (cost_micro, data.amount * 5, u["id"]),
                    )
                    await db.commit()
            else:
                await db.rollback()
            raise

    return {
        "ok": True,
        "amount": data.amount,
        "hype": meme["hype"] + data.amount,
        "cost": 0 if unlimited else cost,
    }


async def find_recipient(db, raw: str, sender_id: int) -> dict:
    value = (raw or "").strip()
    if value.startswith("@"):
        rows = await db.execute_fetchall(
            "SELECT * FROM users WHERE LOWER(username)=LOWER(?)", (value[1:],)
        )
    elif value.isdigit():
        rows = await db.execute_fetchall("SELECT * FROM users WHERE tg_id=?", (int(value),))
    else:
        rows = await db.execute_fetchall(
            "SELECT * FROM users WHERE LOWER(username)=LOWER(?)", (value,)
        )

    if not rows:
        raise HTTPException(status_code=404, detail="Получатель не найден. Пусть он откроет бота.")
    recipient = dict(rows[0])
    if recipient["id"] == sender_id:
        raise HTTPException(status_code=400, detail="Нельзя перевести самому себе")
    return recipient


@app.get("/api/portfolio")
@money_operation
async def portfolio(user: dict = Depends(current_user)) -> dict:
    async with get_db() as db:
        await currency.release_locked(db, user["id"])
        rows = await db.execute_fetchall(
            "SELECT h.amount, h.avg_price, m.*,"
            " EXISTS(SELECT 1 FROM meme_icons i WHERE i.meme_id = m.id) AS has_icon "
            "FROM holdings h JOIN memes m ON m.id = h.meme_id WHERE h.user_id=? ORDER BY m.theme",
            (user["id"],),
        )
        locked_rows = await db.execute_fetchall(
            "SELECT * FROM locked_holdings WHERE user_id=?", (user["id"],)
        )
        values = await db.execute_fetchall(
            "SELECT balance, paid_balance FROM users WHERE id=?", (user["id"],)
        )
        cosmetics_rows = await db.execute_fetchall(
            "SELECT * FROM cosmetics WHERE price_dross > 0 ORDER BY price_dross"
        )
        owned_codes = {
            r["code"]
            for r in await db.execute_fetchall(
                "SELECT code FROM purchases WHERE user_id=?", (user["id"],)
            )
        }
        transfers = await db.execute_fetchall(
            "SELECT t.*, uf.username AS from_name, ut.username AS to_name, m.title AS meme_title "
            "FROM transfers t "
            "LEFT JOIN users uf ON uf.id = t.from_user "
            "LEFT JOIN users ut ON ut.id = t.to_user "
            "LEFT JOIN memes m ON m.id = t.meme_id "
            "WHERE t.from_user=? OR t.to_user=? ORDER BY t.id DESC LIMIT 10",
            (user["id"], user["id"]),
        )

    locked_map = {
        int(lr["meme_id"]): max(0, int(lr["total"]) - int(lr["released"]))
        for lr in locked_rows
    }
    unlock_map = {int(lr["meme_id"]): lr["end_ts"] for lr in locked_rows}

    items = []
    total_value = 0.0
    invested = 0.0
    for row in rows:
        r = dict(row)
        value = r["amount"] * r["price"]
        total_value += value
        invested += r["amount"] * r["avg_price"]
        items.append(
            {
                "id": r["id"],
                "title": r["title"],
                "emoji": r["emoji"],
                "theme": r["theme"],
                "rarity": r["rarity"],
                "amount": r["amount"],
                "avg_price": round(r["avg_price"], 6),
                "price": round(r["price"], 6),
                "value": round(value, 6),
                "hidden": bool(r.get("hidden")),
                "locked": locked_map.get(r["id"], 0),
                "unlock_at": unlock_map.get(r["id"]),
                "has_icon": bool(r.get("has_icon")),
            }
        )

    have_ids = {item["id"] for item in items}
    for lr in locked_rows:
        remaining = max(0, int(lr["total"]) - int(lr["released"]))
        meme_id = int(lr["meme_id"])
        if remaining <= 0 or meme_id in have_ids:
            continue
        async with get_db() as db:
            memes = await db.execute_fetchall(
                "SELECT m.*, EXISTS(SELECT 1 FROM meme_icons i WHERE i.meme_id=m.id)"
                " AS has_icon FROM memes m WHERE m.id=?",
                (meme_id,),
            )
        if not memes:
            continue
        r = dict(memes[0])
        items.append(
            {
                "id": r["id"],
                "title": r["title"],
                "emoji": r["emoji"],
                "theme": r["theme"],
                "rarity": r["rarity"],
                "amount": 0,
                "avg_price": 0,
                "price": round(r["price"], 6),
                "value": 0,
                "hidden": bool(r.get("hidden")),
                "locked": remaining,
                "unlock_at": lr["end_ts"],
                "has_icon": bool(r.get("has_icon")),
            }
        )

    balance = from_micro(values[0]["balance"])
    return {
        "items": items,
        "user_id": user["id"],
        "balance": balance,
        "paid_balance": from_micro(values[0]["paid_balance"]),
        "total_value": round(total_value, 6),
        "invested": round(invested, 6),
        "profit": round(total_value - invested, 6),
        "net_worth": round(balance + total_value, 6),
        "withdrawals": await withdrawals.list_withdrawals(user["id"]),
        "transfers": [dict(row) for row in transfers],
        "cosmetics": [
            {
                "code": r["code"],
                "title": r["title"],
                "description": r["description"],
                "price_dross": r["price_dross"],
                "owned": r["code"] in owned_codes,
            }
            for r in cosmetics_rows
        ],
    }


@app.post("/api/wallet/topup")
@rate_limit("topup", 10)
async def wallet_topup(data: TopupIn, user: dict = Depends(current_user)) -> dict:
    if not data.terms:
        raise HTTPException(status_code=400, detail="Сначала прими условия использования")
    try:
        invoice_url = await payments.create_dross_invoice(data.dross)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Не удалось создать счёт: {exc}") from exc

    stars = max(1, -(-data.dross // config.DROSS_PER_STAR))
    return {"ok": True, "invoice_url": invoice_url, "dross": data.dross, "stars": stars}


@app.post("/api/wallet/transfer")
@rate_limit("transfer", 30)
@money_operation
async def wallet_transfer(data: TransferIn, user: dict = Depends(current_user)) -> dict:
    amount = round(float(data.amount), 6)
    if amount <= 0:
        raise HTTPException(status_code=400, detail="Сумма должна быть больше нуля")
    amount_micro = to_micro(amount)

    async with get_db() as db:
        recipient = await find_recipient(db, data.to, user["id"])
        cursor = await db.execute(
            "UPDATE users SET balance=balance-?,"
            " paid_balance=paid_balance-MIN(paid_balance, ?)"
            " WHERE id=? AND balance>=?",
            (amount_micro, amount_micro, user["id"], amount_micro),
        )
        if cursor.rowcount != 1:
            raise HTTPException(status_code=400, detail="Недостаточно DROSS")
        try:
            await db.execute(
                "UPDATE users SET balance=balance+? WHERE id=?",
                (amount_micro, recipient["id"]),
            )
            await db.execute(
                "INSERT INTO transfers(from_user, to_user, kind, amount) VALUES(?,?,?,?)",
                (user["id"], recipient["id"], "dross", amount),
            )
            await db.commit()
        except Exception:  # noqa: BLE001 - сбой посреди операции
            if config.TURSO_URL:
                await db.execute(
                    "UPDATE users SET balance=balance+? WHERE id=?",
                    (amount_micro, user["id"]),
                )
                await db.commit()
            else:
                await db.rollback()
            raise
        rows = await db.execute_fetchall("SELECT balance FROM users WHERE id=?", (user["id"],))

    return {
        "ok": True,
        "balance": from_micro(rows[0]["balance"]),
        "to": recipient.get("username") or recipient.get("first_name"),
    }


@app.post("/api/wallet/transfer-coin")
@rate_limit("transfer_coin", 30)
@money_operation
async def wallet_transfer_coin(data: CoinTransferIn, user: dict = Depends(current_user)) -> dict:
    async with get_db() as db:
        recipient = await find_recipient(db, data.to, user["id"])
        await currency.release_locked(db, user["id"], data.meme_id)

        rows = await db.execute_fetchall("SELECT * FROM memes WHERE id=?", (data.meme_id,))
        if not rows:
            raise HTTPException(status_code=404, detail="Монета не найдена")
        meme = dict(rows[0])

        holdings = await db.execute_fetchall(
            "SELECT * FROM holdings WHERE user_id=? AND meme_id=?", (user["id"], data.meme_id)
        )
        if not holdings or holdings[0]["amount"] < data.amount:
            raise HTTPException(status_code=400, detail="Недостаточно монет")

        left = holdings[0]["amount"] - data.amount
        if left == 0:
            cursor = await db.execute(
                "DELETE FROM holdings WHERE user_id=? AND meme_id=? AND amount=?",
                (user["id"], data.meme_id, data.amount),
            )
        else:
            cursor = await db.execute(
                "UPDATE holdings SET amount=amount-? WHERE user_id=? AND meme_id=? AND amount>=?",
                (data.amount, user["id"], data.meme_id, data.amount),
            )
        if cursor.rowcount != 1:
            raise HTTPException(status_code=400, detail="Недостаточно монет")

        try:
            await db.execute(
                "INSERT INTO holdings(user_id, meme_id, amount, avg_price) VALUES(?,?,?,?) "
                "ON CONFLICT(user_id, meme_id) DO UPDATE SET "
                "avg_price=(holdings.avg_price*holdings.amount + excluded.avg_price*excluded.amount)"
                "/(holdings.amount+excluded.amount), "
                "amount=holdings.amount+excluded.amount",
                (recipient["id"], data.meme_id, data.amount, meme["price"]),
            )
            await db.execute(
                "INSERT INTO transfers(from_user, to_user, kind, meme_id, amount) VALUES(?,?,?,?,?)",
                (user["id"], recipient["id"], "coin", data.meme_id, data.amount),
            )
            await db.commit()
        except Exception:  # noqa: BLE001 - сбой посреди операции
            if config.TURSO_URL:
                await db.execute(
                    "INSERT INTO holdings(user_id, meme_id, amount, avg_price) VALUES(?,?,?,?) "
                    "ON CONFLICT(user_id, meme_id) DO UPDATE SET amount=holdings.amount+excluded.amount",
                    (user["id"], data.meme_id, data.amount, holdings[0]["avg_price"]),
                )
                await db.commit()
            else:
                await db.rollback()
            raise

    return {"ok": True, "to": recipient.get("username") or recipient.get("first_name")}


@app.post("/api/report")
@rate_limit("report", 5)
async def report_meme(data: ReportIn, user: dict = Depends(current_user)) -> dict:
    reason = data.reason.strip()
    if len(reason) < 3:
        raise HTTPException(status_code=400, detail="Опиши причину жалобы")
    async with get_db() as db:
        memes = await db.execute_fetchall("SELECT id FROM memes WHERE id=?", (data.meme_id,))
        if not memes:
            raise HTTPException(status_code=404, detail="Валюта не найдена")
        cursor = await db.execute(
            "INSERT INTO reports(reporter_id, meme_id, reason)"
            " SELECT ?,?,? WHERE NOT EXISTS ("
            "  SELECT 1 FROM reports WHERE reporter_id=? AND meme_id=?"
            "  AND created_at > datetime('now','-1 day'))",
            (user["id"], data.meme_id, reason, user["id"], data.meme_id),
        )
        await db.commit()
    if cursor.rowcount != 1:
        raise HTTPException(status_code=400, detail="Ты уже жаловался на эту валюту сегодня")
    return {"ok": True}


@app.post("/api/account/delete")
@money_operation
async def delete_account(data: DeleteAccountIn, user: dict = Depends(current_user)) -> dict:
    if not data.confirm:
        raise HTTPException(status_code=400, detail="Нужно подтверждение удаления")
    async with get_db() as db:
        pending = await db.execute_fetchall(
            "SELECT 1 FROM withdrawals WHERE user_id=? AND status='pending'", (user["id"],)
        )
        if pending:
            raise HTTPException(status_code=400, detail="Сначала дождись решения по выводу")
        await db.execute(
            "DELETE FROM withdrawal_notifications WHERE withdrawal_id IN"
            " (SELECT id FROM withdrawals WHERE user_id=?)",
            (user["id"],),
        )
        for table, column in (
            ("holdings", "user_id"),
            ("clickers", "user_id"),
            ("trades", "user_id"),
            ("withdrawals", "user_id"),
            ("purchases", "user_id"),
            ("currency_drafts", "user_id"),
            ("reports", "reporter_id"),
        ):
            await db.execute(f"DELETE FROM {table} WHERE {column}=?", (user["id"],))
        await db.execute(
            "DELETE FROM transfers WHERE from_user=? OR to_user=?", (user["id"], user["id"])
        )
        # Созданные валюты остаются игровым контентом, но обезличиваются.
        meme_rows = await db.execute_fetchall(
            "SELECT id FROM memes WHERE creator_id=?", (user["id"],)
        )
        for row in meme_rows:
            await db.execute("DELETE FROM meme_icons WHERE meme_id=?", (row["id"],))
        await db.execute("UPDATE memes SET creator_id=NULL WHERE creator_id=?", (user["id"],))
        # Платёжные записи храним для аудита, но без Telegram ID.
        await db.execute("UPDATE star_payments SET tg_id=0 WHERE tg_id=?", (user["tg_id"],))
        await db.execute("INSERT OR IGNORE INTO deleted_users(tg_id) VALUES(?)", (user["tg_id"],))
        await db.execute("DELETE FROM users WHERE id=?", (user["id"],))
        await db.commit()
    return {"ok": True}


@app.get("/api/leaderboard")
async def leaderboard(user: dict = Depends(current_user)) -> dict:
    async with get_db() as db:
        users = await db.execute_fetchall("SELECT id, tg_id, first_name, username, balance FROM users")
        holdings = await db.execute_fetchall(
            "SELECT user_id, SUM(value) AS value FROM ("
            " SELECT h.user_id, h.amount * m.price AS value FROM holdings h"
            "  JOIN memes m ON m.id=h.meme_id WHERE COALESCE(m.hidden,0)=0"
            " UNION ALL"
            " SELECT l.user_id, (l.total-l.released) * m.price AS value"
            "  FROM locked_holdings l JOIN memes m ON m.id=l.meme_id"
            "  WHERE COALESCE(m.hidden,0)=0"
            ") GROUP BY user_id"
        )

    values = {row["user_id"]: row["value"] or 0 for row in holdings}
    board = []
    for row in users:
        if row["tg_id"] == config.OWNER_TG_ID:
            continue
        name = row["first_name"] or row["username"] or "Трейдер"
        balance = from_micro(row["balance"])
        board.append(
            {
                "name": name,
                "balance": balance,
                "net_worth": round(balance + values.get(row["id"], 0), 2),
                "me": row["id"] == user["id"],
            }
        )
    board.sort(key=lambda x: x["net_worth"], reverse=True)
    for index, entry in enumerate(board, start=1):
        entry["rank"] = index
    return {"rows": board[:50]}


@app.get("/api/cosmetics")
async def cosmetics(user: dict = Depends(current_user)) -> dict:
    async with get_db() as db:
        rows = await db.execute_fetchall(
            "SELECT * FROM cosmetics WHERE price_dross > 0 ORDER BY price_dross"
        )
        owned = await db.execute_fetchall("SELECT code FROM purchases WHERE user_id=?", (user["id"],))
    owned_codes = {r["code"] for r in owned}
    return {
        "items": [
            {
                "code": r["code"],
                "title": r["title"],
                "description": r["description"],
                "price_stars": r["price_stars"],
                "price_dross": r["price_dross"],
                "owned": r["code"] in owned_codes,
            }
            for r in rows
        ],
        "note": "Косметика покупается за DROSS и сгорает — это сток внутриигровой валюты.",
    }


@app.post("/api/cosmetics/buy")
@rate_limit("cosmetic", 10)
@money_operation
async def cosmetics_buy(data: CosmeticIn, user: dict = Depends(current_user)) -> dict:
    async with get_db() as db:
        rows = await db.execute_fetchall("SELECT * FROM cosmetics WHERE code=?", (data.code,))
        if not rows:
            raise HTTPException(status_code=404, detail="Товар не найден")
        item = dict(rows[0])
        cost = int(item["price_dross"] or 0)
        if cost <= 0:
            raise HTTPException(status_code=400, detail="Товар недоступен")
        owned = await db.execute_fetchall(
            "SELECT 1 FROM purchases WHERE user_id=? AND code=?", (user["id"], data.code)
        )
        if owned:
            raise HTTPException(status_code=400, detail="Уже куплено")

        cost_micro = to_micro(cost)
        cursor = await db.execute(
            "UPDATE users SET balance=balance-?,"
            " paid_balance=paid_balance-MIN(paid_balance, ?)"
            " WHERE id=? AND balance>=?",
            (cost_micro, cost_micro, user["id"], cost_micro),
        )
        if cursor.rowcount != 1:
            raise HTTPException(status_code=400, detail=f"Нужно {cost} DROSS")
        try:
            await db.execute(
                "INSERT INTO purchases(user_id, code) VALUES(?,?)", (user["id"], data.code)
            )
            await db.commit()
        except Exception:  # noqa: BLE001
            if config.TURSO_URL:
                await db.execute(
                    "UPDATE users SET balance=balance+?, paid_balance=paid_balance+?"
                    " WHERE id=?",
                    (cost_micro, cost_micro, user["id"]),
                )
                await db.commit()
            else:
                await db.rollback()
            raise
        values = await db.execute_fetchall(
            "SELECT balance FROM users WHERE id=?", (user["id"],)
        )
    return {"ok": True, "code": data.code, "balance": from_micro(values[0]["balance"])}


@app.post("/api/currency/draft")
@rate_limit("draft", 10)
async def currency_draft(data: DraftIn, user: dict = Depends(current_user)) -> dict:
    if not data.terms:
        raise HTTPException(status_code=400, detail="Сначала прими условия использования")
    ticker, title, emoji, description = parse_draft(data)
    icon_data = prepare_icon(data.icon)
    deposit = config.CREATE_STARS_CAP

    async with get_db() as db:
        await expire_stale_drafts(db, user)

        existing = await db.execute_fetchall(
            "SELECT id FROM currency_drafts WHERE user_id=? AND status='pending'", (user["id"],)
        )
        if existing:
            raise HTTPException(status_code=400, detail="У тебя уже есть незавершённое создание")

        cursor = await db.execute(
            "INSERT INTO currency_drafts(user_id, ticker, title, emoji, description, deposit, icon)"
            " VALUES(?,?,?,?,?,?,?)",
            (user["id"], ticker, title, emoji, description, deposit, icon_data),
        )
        draft_id = cursor.lastrowid
        await db.commit()

    try:
        invoice_url = await payments.create_currency_invoice(draft_id, title)
    except Exception as exc:  # noqa: BLE001
        async with get_db() as db:
            await db.execute("UPDATE currency_drafts SET status='cancelled' WHERE id=?", (draft_id,))
            await db.commit()
        raise HTTPException(status_code=502, detail=f"Не удалось создать счёт: {exc}") from exc

    return {
        "draft_id": draft_id,
        "invoice_url": invoice_url,
        "stars": config.CURRENCY_STARS,
        "deposit": deposit,
    }


@app.post("/api/currency/draft/{draft_id}/cancel")
async def currency_draft_cancel(draft_id: int, user: dict = Depends(current_user)) -> dict:
    async with get_db() as db:
        rows = await db.execute_fetchall(
            "SELECT * FROM currency_drafts WHERE id=? AND user_id=? AND status='pending'",
            (draft_id, user["id"]),
        )
        if not rows:
            raise HTTPException(status_code=404, detail="Черновик не найден")
        await db.execute("UPDATE currency_drafts SET status='cancelled' WHERE id=?", (draft_id,))
        await db.commit()
    return {"ok": True}


@app.get("/api/currency/draft/{draft_id}")
async def currency_draft_status(draft_id: int, user: dict = Depends(current_user)) -> dict:
    async with get_db() as db:
        rows = await db.execute_fetchall(
            "SELECT * FROM currency_drafts WHERE id=? AND user_id=?", (draft_id, user["id"])
        )
    if not rows:
        raise HTTPException(status_code=404, detail="Создание не найдено")

    draft = dict(rows[0])
    return {
        "id": draft["id"],
        "status": draft["status"],
        "meme_id": draft["meme_id"],
        "title": draft["title"],
        "ticker": draft["ticker"],
        "stars": config.CURRENCY_STARS,
    }


@app.post("/api/currency/create-free")
@rate_limit("create", 10)
@money_operation
async def currency_create_free(data: DraftIn, user: dict = Depends(current_user)) -> dict:
    if user["tg_id"] != config.OWNER_TG_ID:
        raise HTTPException(status_code=403, detail="Бесплатное создание доступно только владельцу")

    ticker, title, emoji, description = parse_draft(data)
    icon_data = prepare_icon(data.icon)
    deposit = config.CREATE_STARS_CAP

    async with get_db() as db:
        await expire_stale_drafts(db, user)

        existing = await db.execute_fetchall(
            "SELECT id FROM currency_drafts WHERE user_id=? AND status='pending'", (user["id"],)
        )
        if existing:
            raise HTTPException(status_code=400, detail="У тебя уже есть незавершённое создание")

        cursor = await db.execute(
            "INSERT INTO currency_drafts(user_id, ticker, title, emoji, description, deposit, icon)"
            " VALUES(?,?,?,?,?,?,?)",
            (user["id"], ticker, title, emoji, description, deposit, icon_data),
        )
        draft_id = cursor.lastrowid
        await db.commit()

    meme_id = await currency.finalize_draft(draft_id)
    if not meme_id:
        raise HTTPException(status_code=500, detail="Не удалось создать валюту")

    return {
        "ok": True,
        "meme_id": meme_id,
        "deposit": deposit,
        "price": round(max(deposit / config.CREATE_SUPPLY, config.MIN_PRICE), 6),
    }


@app.post("/api/withdraw")
@rate_limit("withdraw", 3)
@money_operation
async def withdraw_dross(data: WithdrawIn, user: dict = Depends(current_user)) -> dict:
    if not config.WITHDRAWALS_ENABLED:
        raise HTTPException(
            status_code=403,
            detail="Вывод в звёзды отключён: DROSS — внутриигровая валюта без денежной стоимости",
        )
    try:
        request = await withdrawals.create_withdrawal(user["id"], data.stars)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Уведомление владельцу отправит фоновый notifier с ретраями.
    return {"ok": True, **request}


# ---------- static ----------

app.mount("/static", StaticFiles(directory=str(config.WEB_DIR)), name="static")


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(config.WEB_DIR / "index.html")


@app.get("/terms")
async def terms_page() -> FileResponse:
    return FileResponse(config.WEB_DIR / "terms.html")


@app.get("/privacy")
async def privacy_page() -> FileResponse:
    return FileResponse(config.WEB_DIR / "privacy.html")


@app.get("/health")
async def health() -> dict:
    return {"ok": True}


@app.get("/api/status")
async def status(user: dict = Depends(current_user)) -> dict:
    if user["tg_id"] != config.OWNER_TG_ID:
        raise HTTPException(status_code=403, detail="Только для владельца")
    return {
        "started": bool(bot_state.get("started")),
        "polling": bool(bot_state.get("polling")),
        "username": bot_state.get("username"),
        "error": bool(bot_state.get("error")),
        "ts": bot_state.get("ts"),
    }


@app.get("/api/admin/reports")
async def admin_reports(user: dict = Depends(current_user)) -> dict:
    if user["tg_id"] != config.OWNER_TG_ID:
        raise HTTPException(status_code=403, detail="Только для владельца")
    async with get_db() as db:
        rows = await db.execute_fetchall(
            "SELECT r.id, r.meme_id, r.reason, r.status, r.created_at,"
            " m.title, u.username, u.tg_id AS reporter_tg"
            " FROM reports r LEFT JOIN memes m ON m.id=r.meme_id"
            " LEFT JOIN users u ON u.id=r.reporter_id"
            " ORDER BY r.id DESC LIMIT 50"
        )
    return {"reports": [dict(row) for row in rows]}


@app.get("/api/admin/memes")
async def admin_memes(user: dict = Depends(current_user)) -> dict:
    if user["tg_id"] != config.OWNER_TG_ID:
        raise HTTPException(status_code=403, detail="Только для владельца")
    async with get_db() as db:
        rows = await db.execute_fetchall(
            "SELECT m.id, m.title, m.slug, m.supply, m.circulating, m.hidden,"
            " m.creator_id, u.tg_id AS creator_tg, u.username,"
            " (SELECT amount FROM holdings h WHERE h.user_id=m.creator_id"
            "  AND h.meme_id=m.id) AS creator_holding,"
            " (SELECT total-released FROM locked_holdings l WHERE l.user_id=m.creator_id"
            "  AND l.meme_id=m.id) AS creator_locked"
            " FROM memes m LEFT JOIN users u ON u.id=m.creator_id"
            " WHERE m.slug LIKE 'user-%' ORDER BY m.id DESC LIMIT 200"
        )
    return {"memes": [dict(row) for row in rows]}


@app.get("/api/admin/withdrawals")
async def admin_withdrawals(
    status: str = "pending", user: dict = Depends(current_user)
) -> dict:
    if user["tg_id"] != config.OWNER_TG_ID:
        raise HTTPException(status_code=403, detail="Только для владельца")
    async with get_db() as db:
        rows = await db.execute_fetchall(
            "SELECT w.*, u.tg_id, u.username, u.first_name,"
            " COALESCE(n.sent,0) AS notified, COALESCE(n.attempts,0) AS attempts,"
            " COALESCE(n.status,'pending') AS notify_status, n.last_error"
            " FROM withdrawals w LEFT JOIN users u ON u.id=w.user_id"
            " LEFT JOIN withdrawal_notifications n ON n.withdrawal_id=w.id"
            " WHERE (?='all' OR w.status=?) ORDER BY w.id DESC LIMIT 100",
            (status, status),
        )
    return {"withdrawals": [dict(row) for row in rows]}


@app.post("/api/admin/reports/{report_id}/close")
async def admin_report_close(
    report_id: int,
    data: CloseReportIn | None = None,
    user: dict = Depends(current_user),
) -> dict:
    if user["tg_id"] != config.OWNER_TG_ID:
        raise HTTPException(status_code=403, detail="Только для владельца")
    hide = True if data is None else data.hide_meme
    async with get_db() as db:
        rows = await db.execute_fetchall("SELECT meme_id FROM reports WHERE id=?", (report_id,))
        if not rows:
            raise HTTPException(status_code=404, detail="Жалоба не найдена")
        await db.execute("UPDATE reports SET status='closed' WHERE id=?", (report_id,))
        meme_id = rows[0]["meme_id"]
        if hide and meme_id:
            await db.execute("UPDATE memes SET hidden=1 WHERE id=?", (meme_id,))
        await db.commit()
    if hide and meme_id:
        _invalidate_candles(meme_id)
    return {"ok": True, "hidden": bool(hide and meme_id), "meme_id": meme_id}


@app.post("/api/admin/ban")
async def admin_ban(data: AdminBanIn, user: dict = Depends(current_user)) -> dict:
    if user["tg_id"] != config.OWNER_TG_ID:
        raise HTTPException(status_code=403, detail="Только для владельца")
    if data.tg_id == config.OWNER_TG_ID:
        raise HTTPException(status_code=400, detail="Владельца банить нельзя")
    async with get_db() as db:
        cursor = await db.execute(
            "UPDATE users SET banned=? WHERE tg_id=?",
            (1 if data.banned else 0, data.tg_id),
        )
        await db.commit()
    if cursor.rowcount != 1:
        raise HTTPException(status_code=404, detail="Пользователь не найден")
    return {"ok": True, "banned": data.banned}


@app.post("/api/admin/memes/{meme_id}/hide")
async def admin_hide_meme(meme_id: int, data: AdminHideIn, user: dict = Depends(current_user)) -> dict:
    if user["tg_id"] != config.OWNER_TG_ID:
        raise HTTPException(status_code=403, detail="Только для владельца")
    async with get_db() as db:
        cursor = await db.execute(
            "UPDATE memes SET hidden=? WHERE id=?", (1 if data.hidden else 0, meme_id)
        )
        await db.commit()
    if cursor.rowcount != 1:
        raise HTTPException(status_code=404, detail="Мем не найден")
    _invalidate_candles(meme_id)
    return {"ok": True, "hidden": data.hidden}


@app.get("/api/metrics")
async def metrics(user: dict = Depends(current_user)) -> dict:
    if user["tg_id"] != config.OWNER_TG_ID:
        raise HTTPException(status_code=403, detail="Только для владельца")
    async with get_db() as db:
        users = await db.execute_fetchall("SELECT COUNT(*) AS n FROM users")
        memes = await db.execute_fetchall("SELECT COUNT(*) AS n FROM memes")
        trades = await db.execute_fetchall("SELECT COUNT(*) AS n, COALESCE(SUM(amount*price),0) AS v FROM trades")
        payments = await db.execute_fetchall("SELECT COUNT(*) AS n FROM star_payments")
        open_reports = await db.execute_fetchall(
            "SELECT COUNT(*) AS n FROM reports WHERE status='open'"
        )
        pending_wd = await db.execute_fetchall(
            "SELECT COUNT(*) AS n FROM withdrawals WHERE status='pending'"
        )
    return {
        "users": users[0]["n"],
        "memes": memes[0]["n"],
        "trades": trades[0]["n"],
        "trade_volume": round(trades[0]["v"] or 0, 2),
        "star_payments": payments[0]["n"],
        "open_reports": open_reports[0]["n"],
        "pending_withdrawals": pending_wd[0]["n"],
    }


@app.get("/api/db")
async def db_info(user: dict = Depends(current_user)) -> dict:
    if user["tg_id"] != config.OWNER_TG_ID:
        raise HTTPException(status_code=403, detail="Только для владельца")
    return {"backend": "turso" if config.TURSO_URL else "sqlite"}
