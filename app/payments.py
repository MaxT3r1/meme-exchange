from __future__ import annotations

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
