import asyncio
import logging
import os

import uvicorn

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("meme")

_sentry_dsn = os.getenv("SENTRY_DSN", "").strip()
if _sentry_dsn:
    try:
        import sentry_sdk

        sentry_sdk.init(dsn=_sentry_dsn, traces_sample_rate=0.0, send_default_pii=False)
        logger.info("Sentry enabled")
    except Exception as exc:  # noqa: BLE001
        logger.warning("Sentry disabled: %s", exc)

from app import config, netfix

netfix.install()

from app.api import app
from app.bot import start_bot
from app.db import init_db
from app.notifier import notify_loop
from app.pricing import price_loop


async def main() -> None:
    await init_db()
    logger.info("db: %s", config.DB_PATH)
    logger.info("web: %s (dev_mode=%s)", config.WEBAPP_URL, config.DEV_MODE)

    asyncio.create_task(price_loop())
    if config.BOT_TOKEN:
        asyncio.create_task(start_bot())
        asyncio.create_task(notify_loop())
        logger.info("bot polling enabled")
    else:
        logger.warning("BOT_TOKEN пустой — бот не запущен, только веб")

    server = uvicorn.Server(
        uvicorn.Config(app, host=config.HOST, port=config.PORT, log_level="info", loop="asyncio")
    )
    await server.serve()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
