from __future__ import annotations

import asyncio
import time

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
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

from . import config
from .currency import credit_dross, finalize_draft

dp = Dispatcher()

bot_state: dict = {"started": False, "polling": False, "username": None, "error": None, "ts": None}

BUY_PACKAGES = [50, 100, 250]


def main_keyboard() -> InlineKeyboardMarkup:
    url = config.WEBAPP_URL
    if url.startswith("https://"):
        button = InlineKeyboardButton(text="📈 Открыть биржу", web_app=WebAppInfo(url=url))
    else:
        # Telegram не принимает http-адреса в web_app, для локальной разработки даём обычную ссылку.
        button = InlineKeyboardButton(text="📈 Открыть биржу", url=url)
    return InlineKeyboardMarkup(inline_keyboard=[[button]])


@dp.message(CommandStart())
async def cmd_start(message: Message) -> None:
    await message.answer(
        "💀 <b>МЕМ-БИРЖА</b>\n\n"
        "Мемы — это активы. Покупай, продавай, хайпуй и собирай редкие экземпляры.\n\n"
        "Валюта — <b>DROSS</b>. Заходи каждый день за бонусом и держи стрик.\n\n"
        "💱 Курс: 1 ⭐ = <b>{rate}</b> DROSS\n"
        "Пополнить: /buy".format(rate=config.DROSS_PER_STAR),
        reply_markup=main_keyboard(),
        parse_mode="HTML",
    )


@dp.message(Command("rate"))
async def cmd_rate(message: Message) -> None:
    rate = config.DROSS_PER_STAR
    await message.answer(
        f"💱 <b>Курс</b>: 1 ⭐ = {rate} DROSS\n\n"
        f"Пополнить DROSS: /buy",
        parse_mode="HTML",
    )


@dp.message(Command("buy"))
async def cmd_buy(message: Message) -> None:
    rate = config.DROSS_PER_STAR
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=f"{stars} ⭐ → {stars * rate} DROSS", callback_data=f"buy:{stars}")]
            for stars in BUY_PACKAGES
        ]
    )
    await message.answer(
        f"💱 <b>Пополнение DROSS</b>\nКурс: 1 ⭐ = {rate} DROSS\n\nВыбери пакет:",
        reply_markup=keyboard,
        parse_mode="HTML",
    )


@dp.callback_query(F.data.startswith("buy:"))
async def on_buy(callback: CallbackQuery) -> None:
    try:
        stars = int(callback.data.split(":", 1)[1])
    except ValueError:
        await callback.answer("Ошибка", show_alert=True)
        return

    dross = stars * config.DROSS_PER_STAR
    await callback.answer()
    await callback.bot.send_invoice(
        chat_id=callback.from_user.id,
        title="Покупка DROSS",
        description=f"{dross} DROSS за {stars} ⭐",
        payload=f"dross:{dross}",
        provider_token="",
        currency="XTR",
        prices=[LabeledPrice(label=f"{dross} DROSS", amount=stars)],
    )


@dp.pre_checkout_query()
async def on_pre_checkout(query: PreCheckoutQuery) -> None:
    await query.answer(ok=True)


@dp.message(F.successful_payment)
async def on_successful_payment(message: Message) -> None:
    payment = message.successful_payment
    payload = (payment.invoice_payload if payment else "") or ""

    if payload.startswith("dross:"):
        try:
            amount = int(payload.split(":", 1)[1])
        except ValueError:
            return
        user = message.from_user
        balance = await credit_dross(user.id, amount, user.username, user.first_name)
        await message.answer(f"✅ +{amount} DROSS\nБаланс: {balance} DROSS")
        return

    if payload.startswith("currency:"):
        try:
            draft_id = int(payload.split(":", 1)[1])
        except ValueError:
            return
        meme_id = await finalize_draft(draft_id)
        if meme_id:
            await message.answer("✅ Валюта создана! Открой биржу — она уже на рынке.")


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
                BotCommand(command="buy", description="Купить DROSS за звёзды"),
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
