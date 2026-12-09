import asyncio
import hashlib
import hmac
import json
import os
import tempfile
import time
import urllib.parse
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
    for suffix in ("", "-wal", "-shm"):
        path = Path(str(TEST_DB) + suffix)
        if path.exists():
            path.unlink()
    run(dbmod.init_db())
    yield


async def make_user(
    tg_id: int = 1, balance_dross: float = 1_000_000, paid_dross: float = 0
) -> dict:
    async with dbmod.get_db() as db:
        await db.execute(
            "INSERT INTO users(tg_id, username, first_name, balance, paid_balance)"
            " VALUES(?,?,?,?,?)",
            (tg_id, "tester", "Tester", to_micro(balance_dross), to_micro(paid_dross)),
        )
        await db.execute(
            "INSERT INTO memes(slug, title, emoji, theme, rarity, base_price, price,"
            " prev_price, supply, circulating, liquidity) VALUES('test','Test','🪙','memes',"
            "'common',100,100,100,1000000,0,1000000000000)"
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
        async with dbmod.get_db() as db:
            rows = await db.execute_fetchall(
                "SELECT paid_balance FROM users WHERE tg_id=?", (777,)
            )
        assert rows[0]["paid_balance"] == amount

    run(scenario())


def test_pump_and_dump_exploit_is_closed():
    async def scenario():
        user = await make_user(balance_dross=1000)
        async with dbmod.get_db() as db:
            await db.execute(
                "INSERT INTO memes(slug, title, emoji, theme, rarity, base_price, price,"
                " prev_price, supply, circulating, liquidity) VALUES('pump','Pump','🪙','memes',"
                "'common',0.001,0.001,0.001,10000000,10000000,1000000000000)"
            )
            await db.execute(
                "INSERT INTO holdings(user_id, meme_id, amount, avg_price)"
                " VALUES(?, (SELECT id FROM memes WHERE slug='pump'), ?, 0.001)",
                (user["id"], 10_000_000),
            )
            await db.commit()

        meme_id = 2
        await api.sell(api.TradeIn(meme_id=meme_id, amount=100), user)
        for _ in range(100):
            await api.buy(api.TradeIn(meme_id=meme_id, amount=1), user)

        async with dbmod.get_db() as db:
            rows = await db.execute_fetchall("SELECT price FROM memes WHERE id=?", (meme_id,))
        assert rows[0]["price"] < 0.0011  # мелкие покупки больше не пампят

        await api.sell(api.TradeIn(meme_id=meme_id, amount=9_999_900), user)
        final = await get_balance(user["id"])
        assert final < 8_000  # до фикса было ~22 000
        async with dbmod.get_db() as db:
            rows = await db.execute_fetchall(
                "SELECT paid_balance FROM users WHERE id=?", (user["id"],)
            )
        assert rows[0]["paid_balance"] == 0  # выводить нечего, paid не вырос

    run(scenario())


def test_concurrent_sell_only_one_wins():
    async def scenario():
        user = await make_user()
        await api.buy(api.TradeIn(meme_id=1, amount=5), user)
        results = await asyncio.gather(
            api.sell(api.TradeIn(meme_id=1, amount=5), user),
            api.sell(api.TradeIn(meme_id=1, amount=5), user),
            return_exceptions=True,
        )
        errors = [r for r in results if isinstance(r, HTTPException)]
        assert len(errors) == 1

    run(scenario())


def test_seed_memes_creates_market():
    async def scenario():
        config_seed = api.config.SEED_MEMES
        api.config.SEED_MEMES = True
        try:
            await dbmod.init_db()
            async with dbmod.get_db() as db:
                rows = await db.execute_fetchall("SELECT COUNT(*) AS n FROM memes")
            assert rows[0]["n"] >= len(dbmod.SEED_MEMES)
        finally:
            api.config.SEED_MEMES = config_seed

    run(scenario())


def test_withdraw_works_when_enabled():
    async def scenario():
        user = await make_user(balance_dross=20_000, paid_dross=20_000)
        enabled = api.config.WITHDRAWALS_ENABLED
        api.config.WITHDRAWALS_ENABLED = True
        try:
            result = await api.withdraw_dross(api.WithdrawIn(stars=100), user)
            assert result["ok"] is True
            assert result["dross"] == 15_000
            async with dbmod.get_db() as db:
                queued = await db.execute_fetchall(
                    "SELECT sent, attempts FROM withdrawal_notifications"
                    " WHERE withdrawal_id=?",
                    (result["id"],),
                )
            assert queued and queued[0]["sent"] == 0  # уйдёт через notifier
            owner = {**user, "tg_id": 7904089307}
            listed = await api.admin_withdrawals("pending", owner)
            assert any(w["id"] == result["id"] for w in listed["withdrawals"])
        finally:
            api.config.WITHDRAWALS_ENABLED = enabled

    run(scenario())


def test_withdraw_earned_only_rejected():
    async def scenario():
        user = await make_user(balance_dross=20_000, paid_dross=0)
        enabled = api.config.WITHDRAWALS_ENABLED
        api.config.WITHDRAWALS_ENABLED = True
        try:
            with pytest.raises(HTTPException) as exc:
                await api.withdraw_dross(api.WithdrawIn(stars=100), user)
            assert exc.value.status_code == 400
        finally:
            api.config.WITHDRAWALS_ENABLED = enabled

    run(scenario())


def test_paid_balance_spent_before_earned():
    async def scenario():
        user = await make_user(balance_dross=2000, paid_dross=1000)
        await api.buy(api.TradeIn(meme_id=1, amount=10), user)
        async with dbmod.get_db() as db:
            rows = await db.execute_fetchall(
                "SELECT balance, paid_balance FROM users WHERE id=?", (user["id"],)
            )
        assert rows[0]["paid_balance"] == 0
        assert rows[0]["balance"] < to_micro(1000)

    run(scenario())


def test_concurrent_transfer_only_one_wins():
    async def scenario():
        user = await make_user(balance_dross=100)
        async with dbmod.get_db() as db:
            await db.execute(
                "INSERT INTO users(tg_id, username, first_name, balance) VALUES(2,'friend','Friend',0)"
            )
            await db.commit()
        results = await asyncio.gather(
            api.wallet_transfer(api.TransferIn(to="2", amount=100), user),
            api.wallet_transfer(api.TransferIn(to="2", amount=100), user),
            return_exceptions=True,
        )
        errors = [r for r in results if isinstance(r, HTTPException)]
        assert len(errors) == 1

    run(scenario())


def test_creation_price_matches_cap():
    async def scenario():
        user = await make_user()
        async with dbmod.get_db() as db:
            cursor = await db.execute(
                "INSERT INTO currency_drafts(user_id, ticker, title, emoji, deposit)"
                " VALUES(?,?,?,?,?)",
                (user["id"], "CAP1", "Cap", "🪙", api.config.CREATE_STARS_CAP),
            )
            draft_id = cursor.lastrowid
            await db.commit()
        meme_id = await currency.finalize_draft(draft_id)
        assert meme_id
        async with dbmod.get_db() as db:
            rows = await db.execute_fetchall(
                "SELECT price, supply, circulating FROM memes WHERE id=?", (meme_id,)
            )
            holding = await db.execute_fetchall(
                "SELECT amount FROM holdings WHERE user_id=? AND meme_id=?",
                (user["id"], meme_id),
            )
        async with dbmod.get_db() as db:
            locked = await db.execute_fetchall(
                "SELECT total, released FROM locked_holdings WHERE user_id=? AND meme_id=?",
                (user["id"], meme_id),
            )
        row = rows[0]
        unlocked = int(api.config.CREATE_SUPPLY * api.config.CREATOR_UNLOCKED_SHARE)
        assert abs(row["price"] - api.config.CREATE_STARS_CAP / api.config.CREATE_SUPPLY) < 1e-9
        assert row["supply"] == api.config.CREATE_SUPPLY
        assert row["circulating"] == api.config.CREATE_SUPPLY
        assert holding[0]["amount"] == unlocked
        assert locked and locked[0]["total"] == api.config.CREATE_SUPPLY - unlocked

    run(scenario())


def signed_init(tg_id: int = 1) -> str:
    pairs = {
        "auth_date": str(int(time.time())),
        "query_id": "AAE",
        "user": json.dumps({"id": tg_id, "first_name": "Tester", "username": "tester"}),
    }
    check = "\n".join(f"{k}={v}" for k, v in sorted(pairs.items()))
    secret = hmac.new(b"WebAppData", b"000:invalid", hashlib.sha256).digest()
    pairs["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urllib.parse.urlencode(pairs)


def test_report_deduplicates():
    async def scenario():
        user = await make_user()
        await api.report_meme(api.ReportIn(meme_id=1, reason="спам"), user)
        with pytest.raises(HTTPException) as exc:
            await api.report_meme(api.ReportIn(meme_id=1, reason="спам"), user)
        assert exc.value.status_code == 400

    run(scenario())


def test_account_delete_blocks_relogin():
    async def scenario():
        user = await make_user()
        async with dbmod.get_db() as db:
            await db.execute(
                "INSERT INTO star_payments(charge_id, tg_id, kind, amount)"
                " VALUES('del-charge', 1, 'dross', 1000000)"
            )
            cursor = await db.execute(
                "INSERT INTO withdrawals(user_id, stars, dross, fee, status)"
                " VALUES(?,100,15000,0,'paid')",
                (user["id"],),
            )
            wid = cursor.lastrowid
            await db.execute(
                "INSERT INTO withdrawal_notifications(withdrawal_id, sent, status)"
                " VALUES(?,1,'failed')",
                (wid,),
            )
            await db.commit()
        await api.delete_account(api.DeleteAccountIn(confirm=True), user)
        async with dbmod.get_db() as db:
            gone = await db.execute_fetchall("SELECT 1 FROM users WHERE id=?", (user["id"],))
            tomb = await db.execute_fetchall("SELECT 1 FROM deleted_users WHERE tg_id=?", (1,))
            pay = await db.execute_fetchall(
                "SELECT tg_id FROM star_payments WHERE charge_id='del-charge'"
            )
            notes = await db.execute_fetchall("SELECT 1 FROM withdrawal_notifications")
            wds = await db.execute_fetchall("SELECT 1 FROM withdrawals")
        assert pay and pay[0]["tg_id"] == 0
        assert not notes and not wds
        assert not gone and tomb
        with pytest.raises(HTTPException) as exc:
            await api.current_user(signed_init())
        assert exc.value.status_code == 403

    run(scenario())


def test_banned_user_blocked():
    async def scenario():
        user = await make_user()
        async with dbmod.get_db() as db:
            await db.execute("UPDATE users SET banned=1 WHERE id=?", (user["id"],))
            await db.commit()
        with pytest.raises(HTTPException) as exc:
            await api.current_user(signed_init())
        assert exc.value.status_code == 403

    run(scenario())


def test_creation_vesting_prevents_instant_payback():
    async def scenario():
        user = await make_user(balance_dross=0)
        async with dbmod.get_db() as db:
            cursor = await db.execute(
                "INSERT INTO currency_drafts(user_id, ticker, title, emoji, deposit)"
                " VALUES(?,?,?,?,?)",
                (user["id"], "PAY1", "Payback", "🪙", api.config.CREATE_STARS_CAP),
            )
            draft_id = cursor.lastrowid
            await db.commit()
        meme_id = await currency.finalize_draft(draft_id)
        assert meme_id

        async with dbmod.get_db() as db:
            holding = await db.execute_fetchall(
                "SELECT amount FROM holdings WHERE user_id=? AND meme_id=?",
                (user["id"], meme_id),
            )
            locked = await db.execute_fetchall(
                "SELECT total FROM locked_holdings WHERE user_id=? AND meme_id=?",
                (user["id"], meme_id),
            )
            await db.commit()
        assert locked and locked[0]["total"] > 0

        await api.sell(api.TradeIn(meme_id=meme_id, amount=holding[0]["amount"]), user)

        # Эмулируем окончание вестинга.
        async with dbmod.get_db() as db:
            await db.execute(
                "UPDATE locked_holdings SET start_ts=?, end_ts=? WHERE user_id=? AND meme_id=?",
                (int(time.time()) - 100, int(time.time()) - 1, user["id"], meme_id),
            )
            await db.commit()
            await currency.release_locked(db, user["id"], meme_id)
            holding = await db.execute_fetchall(
                "SELECT amount FROM holdings WHERE user_id=? AND meme_id=?",
                (user["id"], meme_id),
            )
        await api.sell(api.TradeIn(meme_id=meme_id, amount=holding[0]["amount"]), user)

        proceeds = await get_balance(user["id"])
        stars_value = api.config.CURRENCY_STARS * api.config.DROSS_PER_STAR
        assert proceeds < stars_value  # вестинг не даёт мгновенную окупаемость
        async with dbmod.get_db() as db:
            rows = await db.execute_fetchall(
                "SELECT paid_balance FROM users WHERE id=?", (user["id"],)
            )
        assert rows[0]["paid_balance"] == 0  # earned DROSS, не для вывода

    run(scenario())

def test_hidden_meme_disappears_from_market():
    async def scenario():
        user = await make_user()
        owner = {**user, "tg_id": 7904089307}
        await api.admin_hide_meme(1, api.AdminHideIn(hidden=True), owner)
        market = await api.market(user)
        assert all(item["id"] != 1 for item in market["memes"])
        with pytest.raises(HTTPException) as exc:
            await api.meme_detail(1, "1d", user)
        assert exc.value.status_code == 404

    run(scenario())


def test_hidden_meme_cannot_be_bought_but_can_be_sold():
    async def scenario():
        user = await make_user(balance_dross=100_000)
        owner = {**user, "tg_id": 7904089307}
        await api.buy(api.TradeIn(meme_id=1, amount=5), user)
        await api.admin_hide_meme(1, api.AdminHideIn(hidden=True), owner)

        with pytest.raises(HTTPException) as exc:
            await api.buy(api.TradeIn(meme_id=1, amount=1), user)
        assert exc.value.status_code == 404

        portfolio = await api.portfolio(user)
        item = next(i for i in portfolio["items"] if i["id"] == 1)
        assert item["hidden"] is True

        board = await api.leaderboard(user)
        me_row = next(r for r in board["rows"] if r["me"])
        me_balance = (await api.me(user))["balance"]
        assert abs(me_row["net_worth"] - me_balance) < 0.01  # скрытый мем не в капитале

        await api.sell(api.TradeIn(meme_id=1, amount=5), user)

    run(scenario())


def test_report_close_hides_meme():
    async def scenario():
        user = await make_user()
        owner = {**user, "tg_id": 7904089307}
        await api.report_meme(api.ReportIn(meme_id=1, reason="спам"), user)
        async with dbmod.get_db() as db:
            report = await db.execute_fetchall("SELECT id FROM reports LIMIT 1")
        await api.admin_report_close(report[0]["id"], None, owner)
        async with dbmod.get_db() as db:
            rows = await db.execute_fetchall("SELECT hidden FROM memes WHERE id=1")
            rep = await db.execute_fetchall("SELECT status FROM reports WHERE id=?", (report[0]["id"],))
        assert rows[0]["hidden"] == 1 and rep[0]["status"] == "closed"

    run(scenario())


def test_concurrent_vesting_release_does_not_double():
    async def scenario():
        user = await make_user()
        now = int(time.time())
        async with dbmod.get_db() as db:
            await db.execute(
                "INSERT INTO holdings(user_id, meme_id, amount, avg_price)"
                " VALUES(?,?,?,?)",
                (user["id"], 1, 2_000_000, 0.002),
            )
            await db.execute(
                "INSERT INTO locked_holdings(user_id, meme_id, total, released, start_ts, end_ts)"
                " VALUES(?,?,?,?,?,?)",
                (user["id"], 1, 8_000_000, 0, now - 15 * 86400, now + 15 * 86400),
            )
            await db.execute(
                "UPDATE memes SET circulating=10000000, price=0.002 WHERE id=1"
            )
            await db.commit()

        async def run_release():
            async with dbmod.get_db() as db:
                await currency.release_locked(db, user["id"], 1)

        await asyncio.gather(run_release(), run_release())

        async with dbmod.get_db() as db:
            locked = await db.execute_fetchall(
                "SELECT released FROM locked_holdings WHERE user_id=? AND meme_id=?",
                (user["id"], 1),
            )
            holding = await db.execute_fetchall(
                "SELECT amount FROM holdings WHERE user_id=? AND meme_id=?",
                (user["id"], 1),
            )
            meme = await db.execute_fetchall(
                "SELECT circulating FROM memes WHERE id=1"
            )
        assert abs(locked[0]["released"] - 4_000_000) <= 10
        assert abs(holding[0]["amount"] - 6_000_000) <= 10
        assert meme[0]["circulating"] == 10_000_000

    run(scenario())


def test_cosmetic_purchase_is_sink():
    async def scenario():
        user = await make_user(balance_dross=10_000)
        result = await api.cosmetics_buy(api.CosmeticIn(code="theme-blood"), user)
        assert result["ok"] is True
        assert result["balance"] == 5_000
        async with dbmod.get_db() as db:
            rows = await db.execute_fetchall(
                "SELECT 1 FROM purchases WHERE user_id=? AND code='theme-blood'",
                (user["id"],),
            )
        assert rows
        with pytest.raises(HTTPException) as exc:
            await api.cosmetics_buy(api.CosmeticIn(code="theme-blood"), user)
        assert exc.value.status_code == 400

    run(scenario())


def test_release_uses_creation_price():
    async def scenario():
        user = await make_user(balance_dross=0)
        async with dbmod.get_db() as db:
            cursor = await db.execute(
                "INSERT INTO currency_drafts(user_id, ticker, title, emoji, deposit)"
                " VALUES(?,?,?,?,?)",
                (user["id"], "AVG1", "Avg", "🪙", api.config.CREATE_STARS_CAP),
            )
            draft = cursor.lastrowid
            await db.commit()
        meme_id = await currency.finalize_draft(draft)
        async with dbmod.get_db() as db:
            await db.execute(
                "UPDATE locked_holdings SET start_ts=?, end_ts=?"
                " WHERE user_id=? AND meme_id=?",
                (int(time.time()) - 100, int(time.time()) - 1, user["id"], meme_id),
            )
            await db.commit()
            await currency.release_locked(db, user["id"], meme_id)
            row = await db.execute_fetchall(
                "SELECT avg_price FROM holdings WHERE user_id=? AND meme_id=?",
                (user["id"], meme_id),
            )
        expected = api.config.CREATE_STARS_CAP / api.config.CREATE_SUPPLY
        assert abs(row[0]["avg_price"] - expected) < 1e-9

    run(scenario())


def test_purge_old_user_memes_migration():
    async def scenario():
        user = await make_user()
        now = int(time.time())
        async with dbmod.get_db() as db:
            await db.execute(
                "DELETE FROM app_migrations WHERE name IN"
                " ('purge_old_user_memes_v1','purge_old_user_memes_v2')"
            )
            cursor = await db.execute(
                "INSERT INTO memes(slug, title, emoji, theme, rarity, base_price,"
                " price, prev_price, supply, circulating, creator_id)"
                " VALUES('user-old','Old','X','user','custom',0.1,0.1,0.1,1000,1000,?)",
                (user["id"],),
            )
            old_id = cursor.lastrowid
            cursor = await db.execute(
                "INSERT INTO memes(slug, title, emoji, theme, rarity, base_price,"
                " price, prev_price, supply, circulating, creator_id)"
                " VALUES('user-new','New','X','user','custom',0.1,0.1,0.1,1000,200,?)",
                (user["id"],),
            )
            new_id = cursor.lastrowid
            await db.execute(
                "INSERT INTO locked_holdings(user_id, meme_id, total, released, start_ts, end_ts)"
                " VALUES(?,?,?,?,?,?)",
                (user["id"], new_id, 800, 0, now, now + 30 * 86400),
            )
            cursor = await db.execute(
                "INSERT INTO memes(slug, title, emoji, theme, rarity, base_price,"
                " price, prev_price, supply, circulating, creator_id, liquidity)"
                " VALUES('user-legacy','Legacy','X','user','custom',0.001,0.001,0.001,1000,1000,?,1000)",
                (user["id"],),
            )
            legacy_id = cursor.lastrowid
            await db.execute(
                "INSERT INTO locked_holdings(user_id, meme_id, total, released, start_ts, end_ts)"
                " VALUES(?,?,?,?,?,?)",
                (user["id"], legacy_id, 800, 0, now, now + 30 * 86400),
            )
            await db.execute(
                "INSERT INTO holdings(user_id, meme_id, amount, avg_price) VALUES(?,?,?,?)",
                (user["id"], old_id, 100, 0.1),
            )
            await db.execute(
                "INSERT INTO trades(user_id, meme_id, side, amount, price) VALUES(?,?,?,?,?)",
                (user["id"], old_id, "buy", 1, 0.1),
            )
            await db.execute(
                "INSERT INTO price_history(meme_id, price, ts) VALUES(?,?,?)",
                (old_id, 0.1, now),
            )
            await db.execute(
                "INSERT INTO meme_icons(meme_id, mime, data) VALUES(?,?,?)",
                (old_id, "image/webp", "x"),
            )
            await db.execute(
                "INSERT INTO reports(reporter_id, meme_id, reason) VALUES(?,?,?)",
                (user["id"], old_id, "test"),
            )
            await db.execute(
                "INSERT INTO transfers(from_user, to_user, kind, meme_id, amount)"
                " VALUES(?,?,?,?,?)",
                (user["id"], user["id"], "coin", old_id, 1),
            )
            cursor = await db.execute(
                "INSERT INTO currency_drafts(user_id, ticker, title, emoji, deposit, status, meme_id)"
                " VALUES(?,?,?,?,?,'paid',?)",
                (user["id"], "OLD1", "Old", "X", 20000, old_id),
            )
            draft_id = cursor.lastrowid
            await db.commit()

        await dbmod.init_db()

        async with dbmod.get_db() as db:
            old = await db.execute_fetchall("SELECT 1 FROM memes WHERE id=?", (old_id,))
            new = await db.execute_fetchall("SELECT 1 FROM memes WHERE id=?", (new_id,))
            test_meme = await db.execute_fetchall(
                "SELECT 1 FROM memes WHERE slug='test'"
            )
            deps = {}
            for table in ("holdings", "trades", "price_history", "meme_icons", "reports"):
                deps[table] = await db.execute_fetchall(
                    f"SELECT 1 FROM {table} WHERE meme_id=?", (old_id,)
                )
            transfer = await db.execute_fetchall(
                "SELECT meme_id FROM transfers WHERE from_user=? AND to_user=?",
                (user["id"], user["id"]),
            )
            draft = await db.execute_fetchall(
                "SELECT status, meme_id FROM currency_drafts WHERE id=?", (draft_id,)
            )
            locked = await db.execute_fetchall(
                "SELECT 1 FROM locked_holdings WHERE meme_id=?", (new_id,)
            )
            flag = await db.execute_fetchall(
                "SELECT 1 FROM app_migrations WHERE name='purge_old_user_memes_v1'"
            )
            purged = await db.execute_fetchall(
                "SELECT 1 FROM purged_user_memes WHERE meme_id=?", (old_id,)
            )
            legacy = await db.execute_fetchall(
                "SELECT 1 FROM memes WHERE id=?", (legacy_id,)
            )
            purged_legacy = await db.execute_fetchall(
                "SELECT 1 FROM purged_user_memes WHERE meme_id=?", (legacy_id,)
            )
            flag2 = await db.execute_fetchall(
                "SELECT 1 FROM app_migrations WHERE name='purge_old_user_memes_v2'"
            )

        assert not old
        assert new and test_meme
        assert all(not rows for rows in deps.values())
        assert transfer and transfer[0]["meme_id"] is None
        assert draft[0]["status"] == "removed" and draft[0]["meme_id"] is None
        assert locked
        assert flag
        assert purged
        assert not legacy and purged_legacy and flag2

    run(scenario())


def test_sell_rejected_when_liquidity_exhausted():
    async def scenario():
        user = await make_user(balance_dross=0)
        async with dbmod.get_db() as db:
            cursor = await db.execute(
                "INSERT INTO memes(slug, title, emoji, theme, rarity, base_price,"
                " price, prev_price, supply, circulating, liquidity)"
                " VALUES('cap','Cap','X','memes','common',0.001,0.001,0.001,10000000,6000000,0)"
            )
            meme_id = cursor.lastrowid
            await db.execute(
                "INSERT INTO holdings(user_id, meme_id, amount, avg_price) VALUES(?,?,?,?)",
                (user["id"], meme_id, 6_000_000, 0.001),
            )
            await db.commit()

        with pytest.raises(HTTPException) as exc:
            await api.sell(api.TradeIn(meme_id=meme_id, amount=6_000_000), user)
        assert exc.value.status_code == 400
        async with dbmod.get_db() as db:
            rows = await db.execute_fetchall(
                "SELECT amount FROM holdings WHERE user_id=? AND meme_id=?",
                (user["id"], meme_id),
            )
        assert rows[0]["amount"] == 6_000_000

    run(scenario())


def test_sell_works_when_liquidity_covers_trade():
    async def scenario():
        user = await make_user(balance_dross=0)
        async with dbmod.get_db() as db:
            cursor = await db.execute(
                "INSERT INTO memes(slug, title, emoji, theme, rarity, base_price,"
                " price, prev_price, supply, circulating, liquidity)"
                " VALUES('cap','Cap','X','memes','common',0.001,0.001,0.001,10000000,6000000,20000)"
            )
            meme_id = cursor.lastrowid
            await db.execute(
                "INSERT INTO holdings(user_id, meme_id, amount, avg_price) VALUES(?,?,?,?)",
                (user["id"], meme_id, 1_000_000, 0.001),
            )
            await db.commit()

        result = await api.sell(api.TradeIn(meme_id=meme_id, amount=1_000_000), user)
        assert result["ok"] is True

    run(scenario())

def test_buy_adds_liquidity_for_sells():
    async def scenario():
        user = await make_user(balance_dross=1_000_000)
        async with dbmod.get_db() as db:
            cursor = await db.execute(
                "INSERT INTO memes(slug, title, emoji, theme, rarity, base_price,"
                " price, prev_price, supply, circulating, liquidity)"
                " VALUES('pool','Pool','X','memes','common',100,100,100,1000,0,0)"
            )
            meme_id = cursor.lastrowid
            await db.commit()

        await api.buy(api.TradeIn(meme_id=meme_id, amount=1), user)
        async with dbmod.get_db() as db:
            rows = await db.execute_fetchall(
                "SELECT liquidity FROM memes WHERE id=?", (meme_id,)
            )
        first = rows[0]["liquidity"]
        assert first > 0

        await api.sell(api.TradeIn(meme_id=meme_id, amount=1), user)
        async with dbmod.get_db() as db:
            rows = await db.execute_fetchall(
                "SELECT liquidity FROM memes WHERE id=?", (meme_id,)
            )
        assert rows[0]["liquidity"] < first

    run(scenario())


def test_buy_not_blocked_by_initial_supply():
    async def scenario():
        user = await make_user(balance_dross=100_000)
        async with dbmod.get_db() as db:
            await db.execute(
                "UPDATE memes SET supply=1000, circulating=1000 WHERE id=1"
            )
            await db.commit()
        result = await api.buy(api.TradeIn(meme_id=1, amount=10), user)
        assert result["ok"] is True

    run(scenario())
