from __future__ import annotations

import asyncio
import logging
import time

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    BotCommand,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    LabeledPrice,
    Message,
    PreCheckoutQuery,
    WebAppInfo,
)

from . import config, withdrawals
from .currency import balance_dross, ensure_user, finalize_draft
from .db import get_db
from .money import to_micro

logger = logging.getLogger("meme.bot")

dp = Dispatcher(storage=MemoryStorage())

bot_state: dict = {"started": False, "polling": False, "username": None, "error": None, "ts": None}

MIN_TOPUP = 1000


class BuyDross(StatesGroup):
    waiting_amount = State()


async def draft_info(draft_id: int) -> dict | None:
    async with get_db() as db:
        rows = await db.execute_fetchall("SELECT * FROM currency_drafts WHERE id=?", (draft_id,))
        if not rows:
            return None
        draft = dict(rows[0])
        users = await db.execute_fetchall("SELECT tg_id FROM users WHERE id=?", (draft["user_id"],))
    draft["tg_id"] = users[0]["tg_id"] if users else None
    return draft


async def remember_payment(
    charge_id: str, tg_id: int, kind: str, amount: int, status: str = "done"
) -> bool:
    """Возвращает False, если этот платёж уже был обработан."""
    async with get_db() as db:
        cursor = await db.execute(
            "INSERT INTO star_payments(charge_id, tg_id, kind, amount, status)"
            " VALUES(?,?,?,?,?) ON CONFLICT(charge_id) DO NOTHING",
            (charge_id, tg_id, kind, amount, status),
        )
        await db.commit()
    return cursor.rowcount == 1


async def payment_info(charge_id: str) -> dict | None:
    async with get_db() as db:
        rows = await db.execute_fetchall(
            "SELECT * FROM star_payments WHERE charge_id=?", (charge_id,)
        )
    return dict(rows[0]) if rows else None


async def set_payment_status(charge_id: str, status: str) -> None:
    async with get_db() as db:
        await db.execute(
            "UPDATE star_payments SET status=? WHERE charge_id=?", (status, charge_id)
        )
        await db.commit()


async def refund_charge(bot: Bot, user_id: int, charge_id: str) -> bool:
    try:
        await bot.refund_star_payment(user_id=user_id, telegram_payment_charge_id=charge_id)
        return True
    except Exception:  # noqa: BLE001
        return False


def main_keyboard() -> InlineKeyboardMarkup:
    url = config.WEBAPP_URL
    if url.startswith("https://"):
        button = InlineKeyboardButton(text="📈 Открыть биржу", web_app=WebAppInfo(url=url))
    else:
        # Telegram не принимает http-адреса в web_app, для локальной разработки даём обычную ссылку.
        button = InlineKeyboardButton(text="📈 Открыть биржу", url=url)
    return InlineKeyboardMarkup(inline_keyboard=[[button]])


def stars_for(dross: int) -> int:
    rate = config.DROSS_PER_STAR
    return max(1, -(-dross // rate))


async def send_topup_invoice(bot: Bot, chat_id: int, dross: int) -> bool:
    stars = stars_for(dross)
    try:
        await bot.send_invoice(
            chat_id=chat_id,
            title="Пополнение DROSS",
            description=f"{dross} DROSS за {stars} ⭐",
            payload=f"dross:{dross}",
            provider_token="",
            currency="XTR",
            prices=[LabeledPrice(label=f"{dross} DROSS", amount=stars)],
        )
        return True
    except Exception:  # noqa: BLE001 - Telegram может отклонить счёт
        await bot.send_message(
            chat_id,
            "Не удалось выставить счёт. Попробуй позже или другую сумму.",
        )
        return False


def parse_amount(text: str) -> int | None:
    cleaned = (text or "").strip().replace(" ", "").replace("_", "").replace(",", "")
    if not cleaned.isdigit():
        return None
    return int(cleaned)


@dp.message(CommandStart())
async def cmd_start(message: Message) -> None:
    await message.answer(
        "💀 <b>МЕМ-БИРЖА</b>\n\n"
        "Мемы — это активы. Покупай, продавай, хайпуй и собирай редкие экземпляры.\n\n"
        "Валюта — <b>DROSS</b>. Заходи каждый день за бонусом и держи стрик.\n\n"
        "Это игра: DROSS и мем-коины — внутриигровые предметы без денежной стоимости.\n\n"
        "💱 Курс: 1 ⭐ = <b>{rate}</b> DROSS\n"
        "Пополнить от 1000 DROSS: /buy".format(rate=config.DROSS_PER_STAR),
        reply_markup=main_keyboard(),
        parse_mode="HTML",
    )


@dp.message(Command("rate"))
async def cmd_rate(message: Message) -> None:
    await message.answer(
        f"💱 <b>Курс покупки</b>: 1 ⭐ = {config.DROSS_PER_STAR} DROSS\n\n"
        "DROSS — внутриигровая валюта. Вывод в звёзды или деньги не предусмотрен.\n"
        "Пополнить: /buy",
        parse_mode="HTML",
    )


@dp.message(Command("terms"))
async def cmd_terms(message: Message) -> None:
    url = f"{config.WEBAPP_URL}/terms"
    await message.answer(
        "📄 <b>Условия использования</b>\n\n"
        "Коротко: это игра. DROSS и мем-коины не являются криптовалютой, "
        "инвестицией или деньгами и не имеют денежной стоимости. "
        "Покупки за Telegram Stars — цифровые товары.\n\n"
        f"Полный текст: {url}",
        parse_mode="HTML",
        disable_web_page_preview=True,
    )


@dp.message(Command("privacy"))
async def cmd_privacy(message: Message) -> None:
    url = f"{config.WEBAPP_URL}/privacy"
    await message.answer(
        "🔒 <b>Конфиденциальность</b>\n\n"
        "Мы храним Telegram ID, имя, игровую статистику и идентификаторы платежей. "
        "Не продаём данные и не используем рекламные трекеры.\n\n"
        f"Подробнее: {url}",
        parse_mode="HTML",
        disable_web_page_preview=True,
    )


def owner_only(message: Message) -> bool:
    return message.from_user.id == config.OWNER_TG_ID


@dp.message(Command("reports"))
async def cmd_reports(message: Message) -> None:
    if not owner_only(message):
        await message.answer("Только владелец")
        return
    async with get_db() as db:
        rows = await db.execute_fetchall(
            "SELECT r.id, r.meme_id, r.reason, r.created_at, m.title, u.username"
            " FROM reports r LEFT JOIN memes m ON m.id=r.meme_id"
            " LEFT JOIN users u ON u.id=r.reporter_id"
            " WHERE r.status='open' ORDER BY r.id DESC LIMIT 10"
        )
    if not rows:
        await message.answer("Открытых жалоб нет.")
        return
    lines = [
        f"#{r['id']} · {r['title'] or r['meme_id']} · @{r['username'] or '?'} · {r['reason']}"
        for r in rows
    ]
    await message.answer(
        "⚠️ <b>Жалобы</b>\n" + "\n".join(lines)
        + "\n\nЗакрыть: /reportclose ID\nЗабанить: /ban TG_ID",
        parse_mode="HTML",
    )


@dp.message(Command("reportclose"))
async def cmd_reportclose(message: Message) -> None:
    if not owner_only(message):
        await message.answer("Только владелец")
        return
    parts = (message.text or "").split()
    if len(parts) < 2 or not parts[1].isdigit():
        await message.answer("Формат: /reportclose ID")
        return
    async with get_db() as db:
        rows = await db.execute_fetchall(
            "SELECT meme_id FROM reports WHERE id=?", (int(parts[1]),)
        )
        if not rows:
            await message.answer("Жалоба не найдена.")
            return
        await db.execute("UPDATE reports SET status='closed' WHERE id=?", (int(parts[1]),))
        await db.execute("UPDATE memes SET hidden=1 WHERE id=?", (rows[0]["meme_id"],))
        await db.commit()
    await message.answer("Жалоба закрыта, валюта скрыта. Вернуть: /unhide MEME_ID")


@dp.message(Command("withdrawals"))
async def cmd_withdrawals(message: Message) -> None:
    if not owner_only(message):
        await message.answer("Только владелец")
        return
    async with get_db() as db:
        rows = await db.execute_fetchall(
            "SELECT w.id, w.stars, w.dross, w.fee, u.username, u.first_name,"
            " COALESCE(n.status,'pending') AS notify_status"
            " FROM withdrawals w JOIN users u ON u.id=w.user_id"
            " LEFT JOIN withdrawal_notifications n ON n.withdrawal_id=w.id"
            " WHERE w.status='pending' ORDER BY w.id DESC LIMIT 10"
        )
    if not rows:
        await message.answer("Заявок на вывод нет.")
        return
    lines = []
    buttons = []
    for r in rows:
        who = r["first_name"] or "Игрок"
        username = f" (@{r['username']})" if r["username"] else ""
        flag = " ⚠️" if r["notify_status"] == "failed" else ""
        lines.append(f"#{r['id']} · {r['stars']} ⭐ · {r['dross']} DROSS · {who}{username}{flag}")
        buttons.append([
            InlineKeyboardButton(text=f"#{r['id']} ✅", callback_data=f"wd:paid:{r['id']}"),
            InlineKeyboardButton(text="❌", callback_data=f"wd:reject:{r['id']}"),
        ])
    await message.answer(
        "💸 <b>Заявки на вывод</b>\n" + "\n".join(lines),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=buttons),
    )


@dp.message(Command("hide"))
async def cmd_hide(message: Message) -> None:
    if not owner_only(message):
        await message.answer("Только владелец")
        return
    parts = (message.text or "").split()
    if len(parts) < 2 or not parts[1].isdigit():
        await message.answer("Формат: /hide MEME_ID")
        return
    async with get_db() as db:
        cursor = await db.execute("UPDATE memes SET hidden=1 WHERE id=?", (int(parts[1]),))
        await db.commit()
    await message.answer("Скрыто." if cursor.rowcount else "Мем не найден.")


@dp.message(Command("unhide"))
async def cmd_unhide(message: Message) -> None:
    if not owner_only(message):
        await message.answer("Только владелец")
        return
    parts = (message.text or "").split()
    if len(parts) < 2 or not parts[1].isdigit():
        await message.answer("Формат: /unhide MEME_ID")
        return
    async with get_db() as db:
        cursor = await db.execute("UPDATE memes SET hidden=0 WHERE id=?", (int(parts[1]),))
        await db.commit()
    await message.answer("Возвращено на рынок." if cursor.rowcount else "Мем не найден.")


@dp.message(Command("ban"))
async def cmd_ban(message: Message) -> None:
    if not owner_only(message):
        await message.answer("Только владелец")
        return
    parts = (message.text or "").split()
    if len(parts) < 2 or not parts[1].isdigit():
        await message.answer("Формат: /ban TG_ID")
        return
    tg_id = int(parts[1])
    if tg_id == config.OWNER_TG_ID:
        await message.answer("Владельца банить нельзя.")
        return
    async with get_db() as db:
        cursor = await db.execute("UPDATE users SET banned=1 WHERE tg_id=?", (tg_id,))
        await db.commit()
    await message.answer("Забанен." if cursor.rowcount else "Пользователь не найден.")


@dp.message(Command("unban"))
async def cmd_unban(message: Message) -> None:
    if not owner_only(message):
        await message.answer("Только владелец")
        return
    parts = (message.text or "").split()
    if len(parts) < 2 or not parts[1].isdigit():
        await message.answer("Формат: /unban TG_ID")
        return
    async with get_db() as db:
        cursor = await db.execute("UPDATE users SET banned=0 WHERE tg_id=?", (int(parts[1]),))
        await db.commit()
    await message.answer("Разбанен." if cursor.rowcount else "Пользователь не найден.")


@dp.message(Command("paysupport"))
async def cmd_paysupport(message: Message) -> None:
    who = message.from_user
    await message.answer(
        "💳 <b>Поддержка по платежам</b>\n\n"
        "Опиши проблему: когда была оплата, сколько звёзд и что не пришло. "
        f"Напиши: {config.SUPPORT_CONTACT}\n\n"
        "Telegram не решает споры по покупкам внутри сервиса — помогаем мы.",
        parse_mode="HTML",
    )
    try:
        name = who.first_name or "Игрок"
        username = f" (@{who.username})" if who.username else ""
        await message.bot.send_message(
            config.OWNER_TG_ID,
            f"💳 Запрос в /paysupport от {name}{username} (id {who.id}). Проверь платежи.",
        )
    except Exception:  # noqa: BLE001 - уведомление не критично
        pass


async def ask_amount(message: Message, state: FSMContext) -> None:
    await state.set_state(BuyDross.waiting_amount)
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="1 000", callback_data="topup:1000"),
                InlineKeyboardButton(text="5 000", callback_data="topup:5000"),
                InlineKeyboardButton(text="10 000", callback_data="topup:10000"),
            ],
            [InlineKeyboardButton(text="Своя сумма", callback_data="topup:custom")],
            [InlineKeyboardButton(text="Отмена", callback_data="topup:cancel")],
        ]
    )
    await message.answer(
        f"💱 <b>Пополнение DROSS</b>\nКурс: 1 ⭐ = {config.DROSS_PER_STAR} DROSS\n"
        "Без комиссии.\n"
        f"Минимум {MIN_TOPUP} DROSS.\n\n"
        "Напиши сумму DROSS (например, 5000) или выбери:",
        reply_markup=keyboard,
        parse_mode="HTML",
    )


@dp.message(Command("buy"))
async def cmd_buy(message: Message, state: FSMContext) -> None:
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) > 1 and parts[1].strip():
        amount = parse_amount(parts[1])
        if amount is None:
            await message.answer("Нужно число. Например: /buy 5000")
            return
        if amount < MIN_TOPUP:
            await message.answer(f"Минимум {MIN_TOPUP} DROSS.")
            return
        await send_topup_invoice(message.bot, message.chat.id, amount)
        return

    await ask_amount(message, state)


@dp.callback_query(F.data.startswith("topup:"))
async def on_topup(callback: CallbackQuery, state: FSMContext) -> None:
    value = callback.data.split(":", 1)[1]
    if value == "cancel":
        await state.clear()
        await callback.answer()
        await callback.message.answer("Отменено")
        return

    if value == "custom":
        await state.set_state(BuyDross.waiting_amount)
        await callback.answer()
        await callback.message.answer(f"Напиши сумму DROSS от {MIN_TOPUP}:")
        return

    amount = parse_amount(value)
    if amount is None:
        await callback.answer("Ошибка", show_alert=True)
        return

    await state.clear()
    await callback.answer()
    await send_topup_invoice(callback.bot, callback.from_user.id, amount)


@dp.message(BuyDross.waiting_amount, F.text)
async def on_amount(message: Message, state: FSMContext) -> None:
    text = (message.text or "").strip()
    if text.startswith("/") or text.lower() in ("отмена", "cancel"):
        await state.clear()
        await message.answer("Отменено")
        return

    amount = parse_amount(text)
    if amount is None:
        await message.answer("Нужно число. Например: 5000")
        return
    if amount < MIN_TOPUP:
        await message.answer(f"Минимум {MIN_TOPUP} DROSS.")
        return

    await state.clear()
    await send_topup_invoice(message.bot, message.chat.id, amount)


def withdraw_buttons(withdrawal_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="✅ Выплачено", callback_data=f"wd:paid:{withdrawal_id}"),
                InlineKeyboardButton(text="❌ Отклонить", callback_data=f"wd:reject:{withdrawal_id}"),
            ]
        ]
    )


def withdraw_confirm_buttons(withdrawal_id: int, action: str) -> InlineKeyboardMarkup:
    label = "✅ Подтвердить выплату" if action == "paid" else "❌ Подтвердить отказ"
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=label, callback_data=f"wdok:{action}:{withdrawal_id}")],
            [InlineKeyboardButton(text="↩️ Назад", callback_data=f"wdcancel:{withdrawal_id}")],
        ]
    )


@dp.callback_query(F.data.startswith("wd:"))
async def on_withdraw_ask(callback: CallbackQuery) -> None:
    if callback.from_user.id != config.OWNER_TG_ID:
        await callback.answer("Только владелец", show_alert=True)
        return

    try:
        _, action, raw_id = callback.data.split(":", 2)
        withdrawal_id = int(raw_id)
    except ValueError:
        await callback.answer("Ошибка", show_alert=True)
        return
    if action not in ("paid", "rejected"):
        await callback.answer("Неизвестное действие", show_alert=True)
        return

    await callback.answer("Подтверди действие")
    try:
        await callback.message.edit_reply_markup(
            reply_markup=withdraw_confirm_buttons(withdrawal_id, action)
        )
    except Exception:  # noqa: BLE001
        pass


@dp.callback_query(F.data.startswith("wdcancel:"))
async def on_withdraw_cancel(callback: CallbackQuery) -> None:
    if callback.from_user.id != config.OWNER_TG_ID:
        await callback.answer("Только владелец", show_alert=True)
        return

    try:
        withdrawal_id = int(callback.data.split(":", 1)[1])
    except ValueError:
        await callback.answer("Ошибка", show_alert=True)
        return

    await callback.answer("Отменено")
    try:
        await callback.message.edit_reply_markup(reply_markup=withdraw_buttons(withdrawal_id))
    except Exception:  # noqa: BLE001
        pass


@dp.callback_query(F.data.startswith("wdok:"))
async def on_withdraw_confirm(callback: CallbackQuery) -> None:
    if callback.from_user.id != config.OWNER_TG_ID:
        await callback.answer("Только владелец", show_alert=True)
        return

    try:
        _, action, raw_id = callback.data.split(":", 2)
        withdrawal_id = int(raw_id)
    except ValueError:
        await callback.answer("Ошибка", show_alert=True)
        return
    if action not in ("paid", "rejected"):
        await callback.answer("Неизвестное действие", show_alert=True)
        return

    status = "paid" if action == "paid" else "rejected"
    item = await withdrawals.set_status(withdrawal_id, status)
    if not item:
        await callback.answer("Заявка не найдена", show_alert=True)
        return

    await callback.answer("Готово")
    try:
        suffix = "выплачено" if status == "paid" else "отклонено"
        await callback.message.edit_text(
            f"{callback.message.text}\n\nСтатус: {suffix}", reply_markup=None
        )
    except Exception:  # noqa: BLE001
        pass

    if item.get("tg_id"):
        if status == "paid":
            await callback.bot.send_message(item["tg_id"], f"✅ Вывод {item['stars']} ⭐ выполнен.")
        else:
            await callback.bot.send_message(
                item["tg_id"],
                f"❌ Заявка на вывод отклонена. {item['dross']} DROSS возвращены на баланс.",
            )


@dp.pre_checkout_query()
async def on_pre_checkout(query: PreCheckoutQuery) -> None:
    payload = query.invoice_payload or ""

    if payload.startswith("dross:"):
        try:
            amount = int(payload.split(":", 1)[1])
        except ValueError:
            await query.answer(ok=False, error_message="Некорректный счёт")
            return
        if amount < MIN_TOPUP or query.total_amount != stars_for(amount):
            await query.answer(ok=False, error_message="Сумма счёта не совпадает")
            return
        await query.answer(ok=True)
        return

    if payload.startswith("currency:"):
        try:
            draft_id = int(payload.split(":", 1)[1])
        except ValueError:
            await query.answer(ok=False, error_message="Некорректный счёт")
            return
        draft = await draft_info(draft_id)
        if not draft or draft["tg_id"] != query.from_user.id:
            await query.answer(ok=False, error_message="Заявка не найдена")
            return
        if draft["status"] != "pending":
            await query.answer(ok=False, error_message="Счёт устарел")
            return
        await query.answer(ok=True)
        return

    await query.answer(ok=False, error_message="Неизвестный платёж")


@dp.message(F.successful_payment)
async def on_successful_payment(message: Message) -> None:
    payment = message.successful_payment
    if not payment:
        return

    payload = (payment.invoice_payload or "") or ""
    charge_id = payment.telegram_payment_charge_id or ""
    user = message.from_user

    if payload.startswith("dross:"):
        try:
            amount = int(payload.split(":", 1)[1])
        except ValueError:
            return
        await ensure_user(user.id, user.username, user.first_name)
        if not charge_id or not await remember_payment(
            charge_id, user.id, "dross", to_micro(amount)
        ):
            await message.answer("Этот платёж уже обработан.")
            return
        balance = await balance_dross(user.id)
        logger.info("dross payment tg=%s amount=%s charge=%s", user.id, amount, charge_id)
        await message.answer(f"✅ +{amount} DROSS\nБаланс: {balance} DROSS")
        return

    if payload.startswith("currency:"):
        try:
            draft_id = int(payload.split(":", 1)[1])
        except ValueError:
            return
        draft = await draft_info(draft_id)
        if not draft or draft["tg_id"] != user.id:
            try:
                if charge_id:
                    await message.bot.refund_star_payment(
                        user_id=user.id, telegram_payment_charge_id=charge_id
                    )
            except Exception:  # noqa: BLE001
                pass
            await message.answer("❌ Заявка на создание не найдена, звёзды возвращены.")
            return
        if not charge_id:
            await message.answer("❌ Не удалось определить платёж. Напиши в /paysupport.")
            return

        marker = await payment_info(charge_id)
        if marker and marker["status"] == "done":
            await message.answer("Этот платёж уже обработан.")
            return
        if marker and marker["status"] == "refunded":
            await message.answer("Платёж уже возвращён.")
            return

        # Новая оплата уже созданной валюты — возвращаем звёзды.
        if not marker and draft["status"] == "paid" and draft["meme_id"]:
            refunded = await refund_charge(message.bot, user.id, charge_id)
            await remember_payment(
                charge_id, user.id, "currency", config.CURRENCY_STARS, status="refunded"
            )
            note = "Звёзды возвращены." if refunded else "Нужен ручной возврат в /paysupport."
            await message.answer(f"Валюта уже создана. {note}")
            return

        if not marker:
            if not await remember_payment(
                charge_id, user.id, "currency", config.CURRENCY_STARS, status="pending"
            ):
                marker = await payment_info(charge_id)
                if marker and marker["status"] == "done":
                    await message.answer("Этот платёж уже обработан.")
                    return

        try:
            meme_id = await finalize_draft(draft_id)
        except Exception:  # noqa: BLE001 - оставляем pending, Telegram повторит
            raise

        if meme_id:
            await set_payment_status(charge_id, "done")
            logger.info("currency created draft=%s charge=%s", draft_id, charge_id)
            await message.answer("✅ Валюта создана! Открой биржу — она уже на рынке.")
        else:
            refunded = await refund_charge(message.bot, user.id, charge_id)
            await set_payment_status(charge_id, "refunded")
            note = "Звёзды возвращены." if refunded else "Возврат сделает владелец."
            await message.answer(f"❌ Не удалось создать валюту. {note}")


async def start_bot() -> None:
    bot = Bot(token=config.BOT_TOKEN)

    while True:
        try:
            me = await bot.me()
            bot_state.update(started=True, username=me.username, error=None, ts=time.time())
            break
        except Exception as exc:  # noqa: BLE001 - сеть может быть недоступна при старте
            bot_state.update(started=False, error=repr(exc), ts=time.time())
            await asyncio.sleep(5)

    try:
        await bot.set_my_commands(
            [
                BotCommand(command="start", description="Открыть мем-биржу"),
                BotCommand(command="rate", description="Курс DROSS к Stars"),
                BotCommand(command="buy", description="Пополнить DROSS"),
                BotCommand(command="terms", description="Условия использования"),
                BotCommand(command="privacy", description="Конфиденциальность"),
                BotCommand(command="paysupport", description="Поддержка по платежам"),
            ]
        )
    except Exception:  # noqa: BLE001 - команды не критичны для работы
        pass

    bot_state["polling"] = True
    try:
        await dp.start_polling(bot)
    except Exception as exc:  # noqa: BLE001
        bot_state.update(polling=False, error=repr(exc), ts=time.time())
        raise
