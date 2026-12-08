from __future__ import annotations

import asyncio
import time

from aiogram import Bot, Dispatcher
from aiogram.filters import CommandStart
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo

from . import config

dp = Dispatcher()

bot_state: dict = {"started": False, "polling": False, "username": None, "error": None, "ts": None}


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
        "Валюта — <b>DROSS</b>. Заходи каждый день за бонусом и держи стрик.",
        reply_markup=main_keyboard(),
        parse_mode="HTML",
    )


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

    bot_state["polling"] = True
    try:
        await dp.start_polling(bot)
    except Exception as exc:  # noqa: BLE001
        bot_state.update(polling=False, error=repr(exc), ts=time.time())
        raise
