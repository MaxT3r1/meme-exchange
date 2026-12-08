from __future__ import annotations

import math

import aiohttp

from . import config


async def tg_call(method: str, payload: dict):
    if not config.BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN не задан")

    url = f"https://api.telegram.org/bot{config.BOT_TOKEN}/{method}"
    async with aiohttp.ClientSession() as session:
        async with session.post(url, json=payload, timeout=aiohttp.ClientTimeout(total=25)) as response:
            data = await response.json(content_type=None)

    if not data.get("ok"):
        raise RuntimeError(data.get("description", "Telegram API error"))
    return data.get("result")


async def create_currency_invoice(draft_id: int, title: str) -> str:
    return await tg_call(
        "createInvoiceLink",
        {
            "title": "Своя валюта",
            "description": f"Создание валюты «{title}» на Мем-бирже",
            "payload": f"currency:{draft_id}",
            "currency": "XTR",
            "prices": [{"label": "Создание валюты", "amount": config.CURRENCY_STARS}],
        },
    )


async def create_dross_invoice(dross: int) -> str:
    stars = max(1, math.ceil(dross / config.DROSS_PER_STAR))
    return await tg_call(
        "createInvoiceLink",
        {
            "title": "Пополнение DROSS",
            "description": f"{dross} DROSS за {stars} ⭐",
            "payload": f"dross:{dross}",
            "currency": "XTR",
            "prices": [{"label": f"{dross} DROSS", "amount": stars}],
        },
    )


async def notify_withdrawal_owner(user: dict, request: dict) -> None:
    name = user.get("first_name") or "Игрок"
    username = user.get("username")
    who = name + (f" (@{username})" if username else "")

    text = (
        f"💸 Заявка на вывод #{request['id']}\n"
        f"Игрок: {who}\n"
        f"Звёзды: {request['stars']} ⭐\n"
        f"Списано: {request['dross']} DROSS (комиссия {request['fee']})\n\n"
        "Выплати звёзды вручную и подтверди заявку."
    )
    keyboard = {
        "inline_keyboard": [
            [
                {"text": "✅ Выплачено", "callback_data": f"wd:paid:{request['id']}"},
                {"text": "❌ Отклонить", "callback_data": f"wd:reject:{request['id']}"},
            ]
        ]
    }
    await tg_call(
        "sendMessage",
        {"chat_id": config.OWNER_TG_ID, "text": text, "reply_markup": keyboard},
    )
