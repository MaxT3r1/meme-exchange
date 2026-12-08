import asyncio

import uvicorn

from app import config, netfix

netfix.install()

from app.api import app
from app.bot import start_bot
from app.db import init_db
from app.pricing import price_loop


async def main() -> None:
    await init_db()
    print(f"[start] db: {config.DB_PATH}")
    print(f"[start] web: {config.WEBAPP_URL}  (dev_mode={config.DEV_MODE})")

    asyncio.create_task(price_loop())
    if config.BOT_TOKEN:
        asyncio.create_task(start_bot())
        print("[start] bot polling enabled")
    else:
        print("[start] BOT_TOKEN пустой — бот не запущен, только веб")

    server = uvicorn.Server(
        uvicorn.Config(app, host=config.HOST, port=config.PORT, log_level="info", loop="asyncio")
    )
    await server.serve()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
