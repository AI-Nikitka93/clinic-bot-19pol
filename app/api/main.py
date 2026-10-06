import os
import httpx
import logging
from fastapi import FastAPI, Request, HTTPException, status, Header, BackgroundTasks
from typing import Optional
from contextlib import asynccontextmanager
from sqladmin import Admin
from sqladmin.authentication import AuthenticationBackend
from app.core.config import settings
from app.core.database import engine
from app.api.admin import (
    UserAdmin, SourceAdmin, SpecialtyAdmin, DoctorAdmin, TicketAdmin, 
    SubscriptionAdmin, HistoryLogAdmin, DashboardView
)
from app.bot.main import bot, dp, set_webhook
from aiogram.types import Update
from app.scraper.tasks import run_single_scrape

logger = logging.getLogger(__name__)

@asynccontextmanager
async def lifespan(app: FastAPI):
    # await set_webhook() # Disabled to prevent Telegram rate-limits on Vercel ephemeral boots
    logger.info(f"Pre-flight check: Environment initialized. Webhook secret configured: {bool(settings.WEBHOOK_SECRET and settings.WEBHOOK_SECRET != 'change_me')}")
    logger.info(f"Pre-flight check: Cron secret configured: {bool(settings.CRON_SECRET and settings.CRON_SECRET != 'change_me')}")
    logger.info(f"Pre-flight check: Admin secret configured: {bool(settings.ADMIN_SECRET and settings.ADMIN_SECRET != 'change_me')}")
    host = settings.DATABASE_URL.split('@')[-1].split('/')[0] if '@' in settings.DATABASE_URL else 'local'
    logger.info(f"Pre-flight check: Database host target: {host}")
    logger.info(f"Pre-flight check: Redis URL configured: {bool(settings.REDIS_URL)}")
    yield

class AdminAuth(AuthenticationBackend):
    async def login(self, request: Request) -> bool:
        form = await request.form()
        password = form.get("password")
        if password == settings.ADMIN_SECRET:
            request.session.update({"token": "admin_token"})
            return True
        return False

    async def logout(self, request: Request) -> bool:
        request.session.clear()
        return True

    async def authenticate(self, request: Request) -> bool:
        token = request.session.get("token")
        if not token:
            return False
        return True

authentication_backend = AdminAuth(secret_key=settings.ADMIN_SECRET)

app = FastAPI(title="Clinic Ticket Monitoring System", lifespan=lifespan)

admin = Admin(app, engine, templates_dir="app/templates", authentication_backend=authentication_backend)

admin.add_view(DashboardView)
admin.add_view(UserAdmin)
admin.add_view(SourceAdmin)
admin.add_view(SpecialtyAdmin)
admin.add_view(DoctorAdmin)
admin.add_view(TicketAdmin)
admin.add_view(SubscriptionAdmin)
admin.add_view(HistoryLogAdmin)

@app.api_route("/health", methods=["GET", "HEAD"])
async def health_check():
    return {"status": "ok"}

@app.get("/api/cron/scrape")
@app.post("/api/cron/scrape")
async def trigger_scrape(
    background_tasks: BackgroundTasks,
    key: Optional[str] = None,
    authorization: Optional[str] = Header(None),
    x_cron_secret: Optional[str] = Header(None, alias="x-cron-secret"),
):
    is_authenticated = False

    if authorization and authorization.lower().startswith("bearer "):
        parts = authorization.split(maxsplit=1)
        if len(parts) == 2 and parts[1].strip() == settings.CRON_SECRET:
            is_authenticated = True

    if x_cron_secret and x_cron_secret.strip() == settings.CRON_SECRET:
        is_authenticated = True

    if key and key.strip() == settings.CRON_SECRET:
        is_authenticated = True

    if not is_authenticated or not settings.CRON_SECRET:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid cron key"
        )

    background_tasks.add_task(run_single_scrape, selective=True)
    return {"status": "success", "message": "Scraper job scheduled successfully"}

@app.post("/api/webhook")
async def telegram_webhook(request: Request, x_telegram_bot_api_secret_token: str = Header(None)):
    if settings.WEBHOOK_SECRET and settings.WEBHOOK_SECRET != "change_me":
        if x_telegram_bot_api_secret_token != settings.WEBHOOK_SECRET:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token")
    update_data = await request.json()
    update = Update.model_validate(update_data, context={"bot": bot})
    await dp.feed_webhook_update(bot, update)
    return {"ok": True}
