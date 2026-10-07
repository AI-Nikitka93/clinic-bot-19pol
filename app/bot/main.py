import asyncio
import logging
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from app.core.config import settings
from app.bot.handlers import base, subscription, info

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)

bot = Bot(token=settings.BOT_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
dp = Dispatcher()

dp.include_router(base.router)
dp.include_router(subscription.router)
dp.include_router(info.router)

async def set_webhook():
    if settings.WEBHOOK_URL:
        # Assuming WEBHOOK_URL is the base URL like https://myapp.vercel.app
        url = f"{settings.WEBHOOK_URL.rstrip('/')}/api/webhook"
        secret = settings.WEBHOOK_SECRET if (settings.WEBHOOK_SECRET and settings.WEBHOOK_SECRET != "change_me") else None
        if secret:
            await bot.set_webhook(url, secret_token=secret)
        else:
            await bot.set_webhook(url)
        logger.info(f"Webhook set to {url}")

