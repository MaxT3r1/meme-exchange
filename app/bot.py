from __future__ import annotations

from aiogram import Bot, Dispatcher
from aiogram.filters import CommandStart
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, Message, WebAppInfo

from . import config

dp = Dispatcher()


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
        "Заходи каждый день за бонусом и держи стрик.",
        reply_markup=main_keyboard(),
        parse_mode="HTML",
    )


async def start_bot() -> None:
    bot = Bot(token=config.BOT_TOKEN)
    await dp.start_polling(bot)
