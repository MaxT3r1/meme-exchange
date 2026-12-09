import asyncio
import os
import tempfile
from pathlib import Path

import pytest
from fastapi import HTTPException

# Конфиг читает окружение при импорте — задаём тестовые значения заранее.
TEST_DB = Path(tempfile.gettempdir()) / "meme_exchange_pytest.db"
os.environ["DB_PATH"] = str(TEST_DB)
os.environ["BOT_TOKEN"] = "000:invalid"
os.environ["DEV_MODE"] = "0"
os.environ["OWNER_TG_ID"] = "7904089307"
os.environ["SEED_MEMES"] = "0"
os.environ["TURSO_URL"] = ""
os.environ["TURSO_TOKEN"] = ""

from app import api, bot as botmod, currency, db as dbmod  # noqa: E402
from app.money import MICRO, to_micro  # noqa: E402


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def fresh_db():
    if TEST_DB.exists():
        TEST_DB.unlink()
    run(dbmod.init_db())
    yield


async def make_user(tg_id: int = 1, balance_dross: float = 1_000_000) -> dict:
    async with dbmod.get_db() as db:
        await db.execute(
            "INSERT INTO users(tg_id, username, first_name, balance) VALUES(?,?,?,?)",
            (tg_id, "tester", "Tester", to_micro(balance_dross)),
        )
        await db.execute(
            "INSERT INTO memes(slug, title, emoji, theme, rarity, base_price, price,"
            " prev_price, supply, circulating) VALUES('test','Test','🪙','memes',"
            "'common',100,100,100,1000000,0)"
        )
        await db.commit()
        rows = await db.execute_fetchall("SELECT * FROM users WHERE tg_id=?", (tg_id,))
    return dict(rows[0])


async def get_balance(user_id: int) -> float:
    async with dbmod.get_db() as db:
        rows = await db.execute_fetchall("SELECT balance FROM users WHERE id=?", (user_id,))
    return rows[0]["balance"] / MICRO


def test_buy_sell_roundtrip_is_loss():
    async def scenario():
        user = await make_user()
        before = await get_balance(user["id"])
        await api.buy(api.TradeIn(meme_id=1, amount=10), user)
        await api.sell(api.TradeIn(meme_id=1, amount=10), user)
        after = await get_balance(user["id"])
        assert after < before

    run(scenario())


def test_double_sell_rejected():
    async def scenario():
        user = await make_user()
        await api.buy(api.TradeIn(meme_id=1, amount=5), user)
        await api.sell(api.TradeIn(meme_id=1, amount=5), user)
        with pytest.raises(HTTPException) as exc:
            await api.sell(api.TradeIn(meme_id=1, amount=5), user)
        assert exc.value.status_code == 400

    run(scenario())


def test_double_claim_rejected():
    async def scenario():
        user = await make_user()
        await api.claim(user)
        with pytest.raises(HTTPException) as exc:
            await api.claim(user)
        assert exc.value.status_code == 400

    run(scenario())


def test_withdraw_disabled():
    async def scenario():
        user = await make_user()
        with pytest.raises(HTTPException) as exc:
            await api.withdraw_dross(api.WithdrawIn(stars=100), user)
        assert exc.value.status_code == 403

    run(scenario())


def test_dross_payment_credited_exactly_once():
    async def scenario():
        await currency.ensure_user(777, "payer", "Payer")
        amount = to_micro(1000)
        assert await botmod.remember_payment("charge-1", 777, "dross", amount) is True
        assert await botmod.remember_payment("charge-1", 777, "dross", amount) is False
        assert await currency.balance_dross(777) == 2000.0

    run(scenario())


def test_credit_dross_uses_micro():
    async def scenario():
        balance = await currency.credit_dross(888, 5000)
        assert balance == 6000.0

    run(scenario())
