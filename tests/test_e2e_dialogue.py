import re
import pytest
import pytest_asyncio
import httpx
import respx
from unittest.mock import AsyncMock, patch
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool
from sqlalchemy import select
from aiogram.methods import SendMessage, AnswerCallbackQuery

from app.api.main import app as fastapi_app
from app.core.config import settings
from app.models.models import Base, User
from app.bot.main import bot
from app.bot.callbacks import TalonListCB
from app.scraper.parser import ProxyManager, proxy_manager, scrape_all_tickets

# ---------------------------------------------------------------------------
# In-Memory SQLite Engine with StaticPool for Fast, Isolated E2E Dialogue Tests
# ---------------------------------------------------------------------------
test_engine = create_async_engine(
    "sqlite+aiosqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestSessionLocal = async_sessionmaker(
    test_engine, class_=AsyncSession, expire_on_commit=False
)


@pytest_asyncio.fixture
async def e2e_db():
    """Setup and teardown in-memory tables for E2E tests."""
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)


@pytest.mark.asyncio
async def test_full_user_telegram_journey(e2e_db):
    """
    E2E Test 1: Emulate full Telegram user journey via /api/webhook using httpx.AsyncClient with ASGITransport:
      - Step A: /start command creates user in database and returns welcome message with main keyboard.
      - Step B: /help command returns help information.
      - Step C: CallbackQuery updates return HTTP 200 OK and invoke callback handlers.
      - Step D: Webhook security secret validation (200 OK with valid token, 401 Unauthorized with invalid/missing token).
    """
    transport = httpx.ASGITransport(app=fastapi_app)

    with patch("app.core.database.AsyncSessionLocal", new=TestSessionLocal), \
         patch("app.bot.handlers.base.AsyncSessionLocal", new=TestSessionLocal), \
         patch("app.bot.handlers.subscription.AsyncSessionLocal", new=TestSessionLocal), \
         patch.object(bot.session, "make_request", new_callable=AsyncMock) as mock_make_request:

        mock_make_request.return_value = True
        orig_webhook_secret = settings.WEBHOOK_SECRET
        settings.WEBHOOK_SECRET = "change_me"

        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            # ---------------------------------------------------------------
            # Step A: /start command
            # ---------------------------------------------------------------
            payload_start = {
                "update_id": 10001,
                "message": {
                    "message_id": 1,
                    "date": 1728000000,
                    "chat": {"id": 12345, "type": "private"},
                    "from": {
                        "id": 12345,
                        "is_bot": False,
                        "first_name": "Test",
                        "username": "testuser",
                    },
                    "text": "/start",
                },
            }

            resp_start = await client.post("/api/webhook", json=payload_start)
            assert resp_start.status_code == 200
            assert resp_start.json() == {"ok": True}

            # Verify user with telegram_id=12345 exists in the database
            async with TestSessionLocal() as session:
                user = await session.scalar(select(User).where(User.telegram_id == 12345))
                assert user is not None
                assert user.telegram_id == 12345
                assert user.username == "testuser"

            # Verify bot sent welcome message with main menu keyboard
            start_messages = [
                c.args[1] for c in mock_make_request.call_args_list
                if isinstance(c.args[1], SendMessage)
            ]
            assert len(start_messages) >= 1
            welcome_msg = start_messages[0]
            assert welcome_msg.chat_id == 12345
            assert "Добро пожаловать в бот мониторинга талонов" in welcome_msg.text
            assert welcome_msg.reply_markup is not None

            # Verify main menu keyboard buttons
            button_texts = [
                btn.text
                for row in welcome_msg.reply_markup.keyboard
                for btn in row
            ]
            assert "🩺 Создать подписку" in button_texts
            assert "📋 Мои подписки" in button_texts
            assert any("Свободные талоны" in b for b in button_texts)
            assert "ℹ️ Как попасть к врачу / Справка" in button_texts

            # ---------------------------------------------------------------
            # Step B: /help command & message
            # ---------------------------------------------------------------
            mock_make_request.reset_mock()
            payload_help = {
                "update_id": 10002,
                "message": {
                    "message_id": 2,
                    "date": 1728000001,
                    "chat": {"id": 12345, "type": "private"},
                    "from": {
                        "id": 12345,
                        "is_bot": False,
                        "first_name": "Test",
                        "username": "testuser",
                    },
                    "text": "/help",
                },
            }

            resp_help = await client.post("/api/webhook", json=payload_help)
            assert resp_help.status_code == 200
            assert resp_help.json() == {"ok": True}

            # Verify bot sent help message
            help_messages = [
                c.args[1] for c in mock_make_request.call_args_list
                if isinstance(c.args[1], SendMessage)
            ]
            assert len(help_messages) >= 1
            help_msg = help_messages[0]
            assert help_msg.chat_id == 12345
            assert "Используйте кнопки меню внизу" in help_msg.text
            assert "🩺 Создать подписку" in help_msg.text

            # ---------------------------------------------------------------
            # Step C: Callback query or inline interaction
            # ---------------------------------------------------------------
            mock_make_request.reset_mock()
            # C.1: Callback query payload (talon_list:spec:1:0 format)
            payload_cb_unregistered = {
                "update_id": 10003,
                "callback_query": {
                    "id": "cb_query_10003",
                    "from": {
                        "id": 12345,
                        "is_bot": False,
                        "first_name": "Test",
                        "username": "testuser",
                    },
                    "message": {
                        "message_id": 10,
                        "date": 1728000002,
                        "chat": {"id": 12345, "type": "private"},
                        "text": "Menu selection",
                    },
                    "chat_instance": "ci_10003",
                    "data": "talon_list:spec:1:0",
                },
            }
            resp_cb1 = await client.post("/api/webhook", json=payload_cb_unregistered)
            assert resp_cb1.status_code == 200
            assert resp_cb1.json() == {"ok": True}

            # C.2: Callback query for TalonListCB ("t:c:0:20:::1")
            talon_cb_data = TalonListCB(a="c", o=0, l=20, spec=1).pack()
            payload_cb_talon = {
                "update_id": 10004,
                "callback_query": {
                    "id": "cb_query_10004",
                    "from": {
                        "id": 12345,
                        "is_bot": False,
                        "first_name": "Test",
                        "username": "testuser",
                    },
                    "message": {
                        "message_id": 11,
                        "date": 1728000003,
                        "chat": {"id": 12345, "type": "private"},
                        "text": "Talon list view",
                    },
                    "chat_instance": "ci_10004",
                    "data": talon_cb_data,
                },
            }
            resp_cb2 = await client.post("/api/webhook", json=payload_cb_talon)
            assert resp_cb2.status_code == 200
            assert resp_cb2.json() == {"ok": True}
            # Verify bot acknowledged the callback
            assert any(
                isinstance(c.args[1], AnswerCallbackQuery)
                for c in mock_make_request.call_args_list
            )

            # ---------------------------------------------------------------
            # Step D: Webhook Security Gate
            # ---------------------------------------------------------------
            original_secret = settings.WEBHOOK_SECRET
            try:
                settings.WEBHOOK_SECRET = "test_secret"

                # Request with wrong secret token -> 401 Unauthorized
                resp_wrong_token = await client.post(
                    "/api/webhook",
                    json=payload_start,
                    headers={"x-telegram-bot-api-secret-token": "wrong"},
                )
                assert resp_wrong_token.status_code == 401
                assert resp_wrong_token.json() == {"detail": "Invalid token"}

                # Request with missing secret token -> 401 Unauthorized
                resp_missing_token = await client.post(
                    "/api/webhook",
                    json=payload_start,
                )
                assert resp_missing_token.status_code == 401
                assert resp_missing_token.json() == {"detail": "Invalid token"}

                # Request with valid secret token -> 200 OK
                resp_valid_token = await client.post(
                    "/api/webhook",
                    json=payload_start,
                    headers={"x-telegram-bot-api-secret-token": "test_secret"},
                )
                assert resp_valid_token.status_code == 200
                assert resp_valid_token.json() == {"ok": True}
            finally:
                settings.WEBHOOK_SECRET = orig_webhook_secret


@pytest.mark.asyncio
async def test_proxy_manager_fallback():
    """
    E2E Test 2: ProxyManager fallback mechanism:
      - Mock direct request to http://self.19crp.by:8028/ticket/ to fail with ConnectTimeout or 403.
      - Mock GitHub proxy list URL (https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/http.txt).
      - Mock proxy request to http://self.19crp.by:8028/ticket/ through proxy to succeed with mock HTML.
      - Verify fallback proxy selection, pool refresh, and successful ticket retrieval.
    """
    # Reset ProxyManager in-memory cache to ensure fresh fetch
    proxy_manager._proxy_cache = []
    proxy_manager._cache_timestamp = None

    html_specs = """
    <html><body>
        <a href="Job/SelectJob?jobId=1">Терапевт</a>
    </body></html>
    """
    html_docs = """
    <html><body>
        <a href="Doctor/SelectDoctor?doctorId=101">Иванов И.И.</a>
    </body></html>
    """
    html_tickets = """
    <html><body>
        <h2>Июль 2026</h2>
        <div class="ticket">
            <div class="ticket-daynumber">25</div>
            <a onclick="orderTicket(1001)">10:00</a>
        </div>
    </body></html>
    """

    with respx.mock:
        # Mock GitHub proxy list URL returning candidate proxies
        respx.get("https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/http.txt").mock(
            return_value=httpx.Response(200, text="1.2.3.4:8080\n5.6.7.8:3128")
        )
        respx.get("https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/http.txt").mock(
            return_value=httpx.Response(500)
        )

        # 1. Direct request fails with ConnectTimeout, then proxy request succeeds
        respx.get(re.compile(r".*(self\.19crp\.by|talon\.by/policlinic/minsk-19crp/order$).*")).mock(
            side_effect=[
                httpx.ConnectTimeout("Direct connection to clinic gateway timed out"),
                httpx.Response(200, text=html_specs),
                httpx.Response(200, text=html_specs),
            ]
        )
        respx.get(re.compile(r".*Job/SelectJob\?jobId=1.*")).mock(
            return_value=httpx.Response(200, text=html_docs)
        )
        for offset in range(5):
            respx.get(re.compile(rf".*(doctorId=101|order/\d+/101).*Offset={offset}")).mock(
                return_value=httpx.Response(200, text=html_tickets if offset == 0 else "<html><body></body></html>")
            )

        # Verify ProxyManager directly
        pm = ProxyManager()
        fetched_proxies = await pm.refresh_proxies()
        assert "http://1.2.3.4:8080" in fetched_proxies
        assert "http://5.6.7.8:3128" in fetched_proxies

        # Verify fallback and data retrieval via scrape_all_tickets
        scraped_data = await scrape_all_tickets(use_proxy_fallback=True)

        assert "Терапевт" in scraped_data
        assert scraped_data["Терапевт"]["id"] == "1"
        assert "Иванов И.И." in scraped_data["Терапевт"]["doctors"]
        doc_data = scraped_data["Терапевт"]["doctors"]["Иванов И.И."]
        assert doc_data["id"] == "101"
        assert "1001" in doc_data["tickets"]
        assert doc_data["tickets"]["1001"] == "2026-07-25 10:00"


@pytest.mark.asyncio
async def test_proxy_manager_fallback_on_403_forbidden():
    """
    E2E Test 2 (Variant): Verify fallback trigger on HTTP 403 Forbidden geoblock:
      - Direct connection returns HTTP 403 Forbidden.
      - GitHub proxy list provides candidate proxies.
      - Proxy request succeeds and retrieves clinic tickets.
    """
    proxy_manager._proxy_cache = []
    proxy_manager._cache_timestamp = None

    html_specs = """
    <html><body>
        <a href="Job/SelectJob?jobId=2">Офтальмолог</a>
    </body></html>
    """
    html_docs = """
    <html><body>
        <a href="Doctor/SelectDoctor?doctorId=202">Петров П.П.</a>
    </body></html>
    """
    html_tickets = """
    <html><body>
        <h2>Август 2026</h2>
        <div class="ticket">
            <div class="ticket-daynumber">15</div>
            <a onclick="orderTicket(2002)">14:30</a>
        </div>
    </body></html>
    """

    with respx.mock:
        respx.get("https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/http.txt").mock(
            return_value=httpx.Response(200, text="1.2.3.4:8080\n5.6.7.8:3128")
        )
        respx.get("https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/http.txt").mock(
            return_value=httpx.Response(500)
        )

        # Direct connection returns 403 Forbidden, followed by proxy success
        respx.get(re.compile(r".*(self\.19crp\.by|talon\.by/policlinic/minsk-19crp/order$).*")).mock(
            side_effect=[
                httpx.Response(403, text="Forbidden - Geoblocked"),
                httpx.Response(200, text=html_specs),
                httpx.Response(200, text=html_specs),
            ]
        )
        respx.get(re.compile(r".*Job/SelectJob\?jobId=2.*")).mock(
            return_value=httpx.Response(200, text=html_docs)
        )
        for offset in range(5):
            respx.get(re.compile(rf".*(doctorId=202|order/\d+/202).*Offset={offset}")).mock(
                return_value=httpx.Response(200, text=html_tickets if offset == 0 else "<html><body></body></html>")
            )

        scraped_data = await scrape_all_tickets(use_proxy_fallback=True)

        assert "Офтальмолог" in scraped_data
        assert "Петров П.П." in scraped_data["Офтальмолог"]["doctors"]
        assert "2002" in scraped_data["Офтальмолог"]["doctors"]["Петров П.П."]["tickets"]
        assert scraped_data["Офтальмолог"]["doctors"]["Петров П.П."]["tickets"]["2002"] == "2026-08-15 14:30"
