import pytest
import httpx
import respx
import pytest_asyncio
from bs4 import BeautifulSoup
from unittest.mock import AsyncMock, patch, MagicMock
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool

# Import the app and modules to test
from app.api.main import app as fastapi_app
from app.core.config import settings
from app.scraper.parser import get_specialties, get_doctors_for_specialty, get_tickets_for_doctor
from app.models.models import Base, User, Source, Specialty, Doctor, Subscription, Ticket

# Setup in-memory sqlite engine for testing
test_engine = create_async_engine("sqlite+aiosqlite:///:memory:", connect_args={"check_same_thread": False}, poolclass=StaticPool)
TestSessionLocal = async_sessionmaker(test_engine, class_=AsyncSession, expire_on_commit=False)

@pytest_asyncio.fixture
async def db_session():
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with TestSessionLocal() as session:
        yield session
    async with test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)

# --- 1. Scraper Parser Tests (SSRF, Pagination, Parsing) ---
@pytest.mark.asyncio
async def test_get_specialties_with_ssrf_protection():
    html = """
    <html><body>
        <a href="Job/SelectJob?jobId=1">Терапевт</a>
        <a href="http://evil.com/ticket/Job/SelectJob?jobId=2">Злобный врач</a>
    </body></html>
    """
    with respx.mock:
        respx.get(re.compile(r".*(self\.19crp\.by|talon\.by).*")).mock(return_value=httpx.Response(200, text=html))
        async with httpx.AsyncClient() as client:
            specs = await get_specialties(client)
            assert len(specs) == 1
            assert specs[0]["id"] == "1"
            assert specs[0]["name"] == "Терапевт"
            assert "evil.com" not in specs[0]["url"]

@pytest.mark.asyncio
async def test_get_doctors_with_ssrf_protection():
    html = """
    <html><body>
        <a href="Doctor/SelectDoctor?doctorId=123">Иванов И.И.</a>
        <a href="http://evil.com/ticket/Doctor/SelectDoctor?doctorId=456">Петров П.П.</a>
    </body></html>
    """
    with respx.mock:
        respx.get("http://test.com/spec").mock(return_value=httpx.Response(200, text=html))
        async with httpx.AsyncClient() as client:
            docs = await get_doctors_for_specialty(client, "http://test.com/spec")
            assert len(docs) == 1
            assert docs[0]["id"] == "123"

@pytest.mark.asyncio
async def test_get_tickets_pagination_and_date():
    html_offset0 = """
    <html><body>
        <h2>Июль 2026</h2>
        <div class="ticket"><div class="ticket-daynumber">25</div><a onclick="orderTicket(1001)">10:00</a></div>
    </body></html>
    """
    html_offset1 = """
    <html><body>
        <h2>Август 2026</h2>
        <div class="ticket"><div class="ticket-daynumber">5</div><a onclick="orderTicket(1002)">11:00</a></div>
    </body></html>
    """
    with respx.mock:
        # Mock offset 0 to 4
        respx.get("http://test.com/doc?Offset=0").mock(return_value=httpx.Response(200, text=html_offset0))
        respx.get("http://test.com/doc?Offset=1").mock(return_value=httpx.Response(200, text=html_offset1))
        empty_html = "<html><body></body></html>"
        respx.get("http://test.com/doc?Offset=2").mock(return_value=httpx.Response(200, text=empty_html))
        respx.get("http://test.com/doc?Offset=3").mock(return_value=httpx.Response(200, text=empty_html))
        respx.get("http://test.com/doc?Offset=4").mock(return_value=httpx.Response(200, text=empty_html))
        async with httpx.AsyncClient() as client:
            tickets = await get_tickets_for_doctor(client, "http://test.com/doc")
            assert len(tickets) == 2
            assert tickets[0]["id"] == "1001"
            assert tickets[0]["date"] == "2026-07-25"
            assert tickets[1]["id"] == "1002"
            assert tickets[1]["date"] == "2026-08-05"

# --- 2. API Tests (Security, Auth, Validation) ---
client = TestClient(fastapi_app)

def test_health_check():
    response = client.get("/health")
    assert response.status_code == 200

@patch("app.api.main.run_single_scrape")
def test_cron_scrape_auth(mock_run_scrape):
    orig_cron_secret = settings.CRON_SECRET
    try:
        settings.CRON_SECRET = "supersecret"
        # Invalid key returns 401
        response = client.get("/api/cron/scrape?key=wrong")
        assert response.status_code == 401

        # Missing key / header returns 401
        response = client.get("/api/cron/scrape")
        assert response.status_code == 401

        # Invalid Authorization header returns 401
        response = client.get("/api/cron/scrape", headers={"Authorization": "Bearer wrong"})
        assert response.status_code == 401

        # Invalid x-cron-secret header returns 401
        response = client.get("/api/cron/scrape", headers={"x-cron-secret": "wrong"})
        assert response.status_code == 401

        # Valid key query parameter returns 200
        response = client.get("/api/cron/scrape?key=supersecret")
        assert response.status_code == 200
        assert response.json() == {"status": "success", "message": "Scraper job scheduled successfully"}

        # Valid Authorization: Bearer <CRON_SECRET> returns 200
        response = client.get("/api/cron/scrape", headers={"Authorization": "Bearer supersecret"})
        assert response.status_code == 200
        assert response.json() == {"status": "success", "message": "Scraper job scheduled successfully"}

        # Valid x-cron-secret header returns 200
        response = client.get("/api/cron/scrape", headers={"x-cron-secret": "supersecret"})
        assert response.status_code == 200
        assert response.json() == {"status": "success", "message": "Scraper job scheduled successfully"}

        # Valid X-Cron-Secret header returns 200
        response = client.get("/api/cron/scrape", headers={"X-Cron-Secret": "supersecret"})
        assert response.status_code == 200
        assert response.json() == {"status": "success", "message": "Scraper job scheduled successfully"}

        # Valid POST request returns 200
        response = client.post("/api/cron/scrape", headers={"Authorization": "Bearer supersecret"})
        assert response.status_code == 200
        assert response.json() == {"status": "success", "message": "Scraper job scheduled successfully"}
    finally:
        settings.CRON_SECRET = orig_cron_secret

def test_telegram_webhook_auth():
    orig_webhook_secret = settings.WEBHOOK_SECRET
    try:
        settings.WEBHOOK_SECRET = "webhooksecret"
        # No header
        response = client.post("/api/webhook", json={"update_id": 1})
        assert response.status_code == 401 # Unauthorized (missing header)
        # Wrong header
        response = client.post("/api/webhook", json={"update_id": 1}, headers={"x-telegram-bot-api-secret-token": "wrong"})
        assert response.status_code == 401
    finally:
        settings.WEBHOOK_SECRET = orig_webhook_secret

# --- 3. Telegram Bot Tests (IDOR in subscription deletion) ---
from app.bot.handlers.subscription import del_subscription
import json

@pytest.mark.asyncio
@patch('app.bot.handlers.subscription.AsyncSessionLocal', new=TestSessionLocal)
async def test_idor_del_subscription(db_session):
    # Setup test data
    user = User(telegram_id=111)
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)

    sub = Subscription(user_id=user.id, source_id=1)
    db_session.add(sub)
    await db_session.commit()
    await db_session.refresh(sub)
    sub_id = sub.id

    # Mock callback query for malicious user (ID 222)
    mock_cb = MagicMock()
    mock_cb.data = f"delsub_{sub_id}"
    mock_cb.from_user.id = 222
    mock_cb.answer = AsyncMock()
    mock_cb.message.edit_text = AsyncMock()

    await del_subscription(mock_cb)

    # Verify subscription was NOT deleted (IDOR protection)
    assert mock_cb.answer.call_args[0][0] == "Ошибка: подписка не найдена или нет прав"
    
    # Mock callback query for owner (ID 111)
    mock_cb.from_user.id = 111
    await del_subscription(mock_cb)
    
    # Verify subscription WAS deleted
    assert mock_cb.answer.call_args[0][0] == "Подписка удалена"

# --- 4. Selective Polling Tests ---
from app.scraper.tasks import run_single_scrape
from app.scraper.parser import scrape_all_tickets
import re

@pytest.mark.asyncio
@patch('app.core.database.AsyncSessionLocal', new=TestSessionLocal)
@patch('app.scraper.tasks.AsyncSessionLocal', new=TestSessionLocal)
@patch('app.scraper.tasks.settings.REDIS_URL', new=None)
@patch('app.scraper.tasks.settings.BOT_TOKEN', new=None)
async def test_smart_selective_polling_filters_doctors(db_session):
    # 1. Create User, Source, Specialty, Doctors (Doctor 1 external_id="101", Doctor 2 external_id="202")
    user = User(telegram_id=999888, username="test_patient")
    source = Source(name="19-я поликлиника", base_url="http://self.19crp.by:8028/ticket/")
    db_session.add_all([user, source])
    await db_session.commit()
    await db_session.refresh(user)
    await db_session.refresh(source)

    specialty = Specialty(source_id=source.id, external_id="1", name="Терапевт")
    db_session.add(specialty)
    await db_session.commit()
    await db_session.refresh(specialty)

    doc1 = Doctor(specialty_id=specialty.id, external_id="101", full_name="Иванов И.И.")
    doc2 = Doctor(specialty_id=specialty.id, external_id="202", full_name="Петров П.П.")
    db_session.add_all([doc1, doc2])
    await db_session.commit()
    await db_session.refresh(doc1)
    await db_session.refresh(doc2)

    # 2. Subscription for Doctor 1 (external_id "101") only
    sub = Subscription(
        user_id=user.id,
        source_id=source.id,
        specialty_id=specialty.id,
        doctor_id=doc1.id,
    )
    db_session.add(sub)
    await db_session.commit()

    # 3. Verification A: Mock parser scrape_all_tickets to verify targeted external IDs
    with patch("app.scraper.tasks.scrape_all_tickets", new_callable=AsyncMock) as mock_scrape:
        mock_scrape.return_value = {}
        await run_single_scrape(selective=True)

        assert mock_scrape.called
        call_kwargs = mock_scrape.call_args.kwargs
        target_ids = call_kwargs.get("target_doctor_ids")
        if target_ids is None and mock_scrape.call_args.args:
            target_ids = mock_scrape.call_args.args[0]

        assert "101" in target_ids
        assert "202" not in target_ids

    # 4. Verification B: Mock HTTP calls to verify Doctor 1 ("101") is requested, Doctor 2 ("202") is ignored
    html_specs = """
    <html><body>
        <a href="Job/SelectJob?jobId=1">Терапевт</a>
    </body></html>
    """
    html_docs = """
    <html><body>
        <a href="Doctor/SelectDoctor?doctorId=101">Иванов И.И.</a>
        <a href="Doctor/SelectDoctor?doctorId=202">Петров П.П.</a>
    </body></html>
    """
    html_tickets_doc101 = """
    <html><body>
        <h2>Июль 2026</h2>
        <div class="ticket"><div class="ticket-daynumber">25</div><a onclick="orderTicket(1001)">10:00</a></div>
    </body></html>
    """

    with respx.mock:
        respx.get(re.compile(r".*(self\.19crp\.by|talon\.by/policlinic/minsk-19crp/order$).*")).mock(return_value=httpx.Response(200, text=html_specs))
        respx.get(re.compile(r".*Job/SelectJob\?jobId=1.*")).mock(return_value=httpx.Response(200, text=html_docs))

        # Doctor 1 ("101") route
        route_doc101 = respx.get(re.compile(r".*Doctor/SelectDoctor\?doctorId=101.*")).mock(
            return_value=httpx.Response(200, text=html_tickets_doc101)
        )
        # Doctor 2 ("202") route
        route_doc202 = respx.get(re.compile(r".*Doctor/SelectDoctor\?doctorId=202.*")).mock(
            return_value=httpx.Response(200, text="<html><body></body></html>")
        )

        scrape_result = await scrape_all_tickets(selective=True)

        # Verify only Doctor 1 ("101") is requested, Doctor 2 ("202") is ignored
        assert route_doc101.called
        assert not route_doc202.called
        assert "Терапевт" in scrape_result
        assert "Иванов И.И." in scrape_result["Терапевт"]["doctors"]
        assert "Петров П.П." not in scrape_result["Терапевт"]["doctors"]


@pytest.mark.asyncio
async def test_proxy_manager_parsing_and_caching():
    from app.scraper.parser import ProxyManager
    import time

    # Format parsing
    assert ProxyManager._parse_proxy_line("192.168.1.1:8080") == "http://192.168.1.1:8080"
    assert ProxyManager._parse_proxy_line("http://192.168.1.1:8080") == "http://192.168.1.1:8080"
    assert ProxyManager._parse_proxy_line("https://192.168.1.1:8080") == "http://192.168.1.1:8080"
    assert ProxyManager._parse_proxy_line("socks5://192.168.1.1:8080") is None
    assert ProxyManager._parse_proxy_line("# Comment") is None
    assert ProxyManager._parse_proxy_line("") is None
    assert ProxyManager._parse_proxy_line("127.0.0.1:") is None
    assert ProxyManager._parse_proxy_line(":8080") is None
    assert ProxyManager._parse_proxy_line("1.1.1.1:abc") is None
    assert ProxyManager._parse_proxy_line("1.1.1.1:0") is None
    assert ProxyManager._parse_proxy_line("1.1.1.1:70000") is None
    assert ProxyManager._parse_proxy_line("abc") is None
    assert ProxyManager._parse_proxy_line("http://") is None

    # Cache TTL
    pm = ProxyManager(ttl=3600.0)
    assert pm._proxy_cache == []
    assert pm._cache_timestamp is None

    pm._proxy_cache = ["http://10.0.0.1:8080", "http://10.0.0.2:8080", "http://10.0.0.3:8080"]
    pm._cache_timestamp = time.time()

    proxies = await pm.get_proxies(limit=2)
    assert len(proxies) == 2
    for p in proxies:
        assert p in pm._proxy_cache


@pytest.mark.asyncio
async def test_scrape_all_tickets_failover_on_403():
    from app.scraper.parser import scrape_all_tickets, proxy_manager

    with patch("app.scraper.parser._scrape_data", new_callable=AsyncMock) as mock_scrape:
        mock_scrape.return_value = {"Терапевт": {"id": "1", "doctors": {}}}
        with patch.object(proxy_manager, "get_proxies", new_callable=AsyncMock) as mock_get_proxies:
            mock_get_proxies.return_value = ["http://mock-proxy:8080"]

            call_count = 0
            async def mock_get(*args, **kwargs):
                nonlocal call_count
                call_count += 1
                resp = MagicMock()
                if call_count == 1:
                    # Direct attempt fails with 403 Forbidden
                    resp.status_code = 403
                else:
                    # Proxy attempt succeeds with 200 OK
                    resp.status_code = 200
                return resp

            with patch("httpx.AsyncClient.get", side_effect=mock_get):
                res = await scrape_all_tickets(target_doctor_ids=None, selective=False)
                assert "Терапевт" in res
                mock_get_proxies.assert_awaited_once()
                mock_scrape.assert_awaited_once()


@pytest.mark.asyncio
async def test_past_tickets_filtered_and_expired():
    from app.models.models import Base, Ticket, Doctor, Specialty, Source
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
    from datetime import date, time, timedelta, datetime, timezone
    from sqlalchemy import select, update, func

    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    today = date.today()
    past_date = today - timedelta(days=5)
    future_date = today + timedelta(days=2)

    async with session_factory() as session:
        src = Source(id=1, name="19-я поликлиника", base_url="http://test")
        spec = Specialty(id=1, source_id=1, external_id="s1", name="Андролог")
        doc = Doctor(id=1, specialty_id=1, external_id="d1", full_name="Варакса А.Н.")
        past_ticket = Ticket(id=101, doctor_id=1, date=past_date, time=time(10, 0), status="available")
        future_ticket = Ticket(id=102, doctor_id=1, date=future_date, time=time(11, 0), status="available")
        session.add_all([src, spec, doc, past_ticket, future_ticket])
        await session.commit()

        # 1. Verify query filter Ticket.date >= func.current_date() returns only future ticket
        stmt = select(Ticket).where(Ticket.status == "available", Ticket.date >= func.current_date())
        res = await session.execute(stmt)
        active_tickets = res.scalars().all()
        assert len(active_tickets) == 1
        assert active_tickets[0].id == 102

        # 2. Verify auto-expiration marks past tickets as booked
        await session.execute(
            update(Ticket)
            .where(Ticket.status == "available", Ticket.date < datetime.now().date())
            .values(status="booked", last_seen_at=datetime.now(timezone.utc))
        )
        await session.commit()

        t_past = await session.get(Ticket, 101)
        t_future = await session.get(Ticket, 102)
        assert t_past.status == "booked"
        assert t_future.status == "available"

    await engine.dispose()


# --- 5. Concurrent Scraper & Live Doctor Refresh Tests ---
import asyncio
from datetime import datetime, date, time, timedelta, timezone
from app.scraper.parser import scrape_doctor_live, _scrape_data
import app.scraper.parser
from app.scraper.tasks import refresh_doctor_live

@pytest.mark.asyncio
async def test_concurrent_scraper_specialties_and_doctors():
    """
    Verify that _scrape_data queries all specialties concurrently
    and queries all doctors' tickets concurrently.
    """
    html_specs = """
    <html><body>
        <a href="Job/SelectJob?jobId=1">Терапевт</a>
        <a href="Job/SelectJob?jobId=2">Хирург</a>
    </body></html>
    """
    html_docs_spec1 = """
    <html><body>
        <a href="Doctor/SelectDoctor?doctorId=101">Иванов И.И.</a>
        <a href="Doctor/SelectDoctor?doctorId=102">Петров П.П.</a>
    </body></html>
    """
    html_docs_spec2 = """
    <html><body>
        <a href="Doctor/SelectDoctor?doctorId=201">Сидоров С.С.</a>
        <a href="Doctor/SelectDoctor?doctorId=202">Кузнецов К.К.</a>
    </body></html>
    """
    html_tickets = """
    <html><body>
        <h2>Октябрь 2026</h2>
        <div class="ticket"><div class="ticket-daynumber">15</div><a onclick="orderTicket(9999)">14:30</a></div>
    </body></html>
    """

    active_spec_calls = 0
    max_spec_concurrency = 0
    active_doc_calls = 0
    max_doc_concurrency = 0

    orig_get_doctors = app.scraper.parser.get_doctors_for_specialty
    orig_get_tickets = app.scraper.parser.get_tickets_for_doctor

    async def tracked_get_doctors(client, url):
        nonlocal active_spec_calls, max_spec_concurrency
        active_spec_calls += 1
        max_spec_concurrency = max(max_spec_concurrency, active_spec_calls)
        await asyncio.sleep(0.02)
        try:
            return await orig_get_doctors(client, url)
        finally:
            active_spec_calls -= 1

    async def tracked_get_tickets(client, url):
        nonlocal active_doc_calls, max_doc_concurrency
        active_doc_calls += 1
        max_doc_concurrency = max(max_doc_concurrency, active_doc_calls)
        await asyncio.sleep(0.02)
        try:
            return await orig_get_tickets(client, url)
        finally:
            active_doc_calls -= 1

    with respx.mock:
        respx.get(re.compile(r".*(self\.19crp\.by|talon\.by/policlinic/minsk-19crp/order$).*")).mock(return_value=httpx.Response(200, text=html_specs))
        respx.get(re.compile(r".*Job/SelectJob\?jobId=1.*")).mock(return_value=httpx.Response(200, text=html_docs_spec1))
        respx.get(re.compile(r".*Job/SelectJob\?jobId=2.*")).mock(return_value=httpx.Response(200, text=html_docs_spec2))
        respx.get(re.compile(r".*Doctor/SelectDoctor\?doctorId=\d+.*")).mock(return_value=httpx.Response(200, text=html_tickets))

        with patch("app.scraper.parser.get_doctors_for_specialty", side_effect=tracked_get_doctors), \
             patch("app.scraper.parser.get_tickets_for_doctor", side_effect=tracked_get_tickets):

            async with httpx.AsyncClient() as client:
                sem = asyncio.Semaphore(10)
                state = await _scrape_data(client, target_ids_set=None, sem=sem)

    # 1. Concurrency verification: both specialties and multiple doctors were queried concurrently
    assert max_spec_concurrency > 1, f"Expected concurrent specialty queries, got max concurrency {max_spec_concurrency}"
    assert max_doc_concurrency > 1, f"Expected concurrent doctor queries, got max concurrency {max_doc_concurrency}"

    # 2. Result verification: all specialties and doctors are present
    assert "Терапевт" in state
    assert "Хирург" in state
    assert "Иванов И.И." in state["Терапевт"]["doctors"]
    assert "Петров П.П." in state["Терапевт"]["doctors"]
    assert "Сидоров С.С." in state["Хирург"]["doctors"]
    assert "Кузнецов К.К." in state["Хирург"]["doctors"]


@pytest.mark.asyncio
async def test_scrape_doctor_live_direct_and_failover():
    """
    Verify scrape_doctor_live direct scraping and failover on 403 Forbidden.
    """
    html_tickets = """
    <html><body>
        <h2>Октябрь 2026</h2>
        <div class="ticket"><div class="ticket-daynumber">20</div><a onclick="orderTicket(5555)">11:15</a></div>
    </body></html>
    """

    # A: Direct successful scrape
    with respx.mock:
        respx.get(re.compile(r".*(Doctor/SelectDoctor\?doctorId=101|order/0/101).*")).mock(return_value=httpx.Response(200, text=html_tickets))
        respx.get(re.compile(r".*(self\.19crp\.by/ticket/?$|talon\.by/policlinic/minsk-19crp/order/?$)")).mock(return_value=httpx.Response(200, text="<html><body></body></html>"))

        tickets = await scrape_doctor_live(doctor_id="101")
        assert len(tickets) > 0
        assert tickets[0]["id"] == "5555"
        assert tickets[0]["time"] == "11:15"

    # B: Direct 403 Forbidden failover to proxy
    from app.scraper.parser import proxy_manager
    with patch.object(proxy_manager, "get_proxies", new_callable=AsyncMock) as mock_get_proxies:
        mock_get_proxies.return_value = ["http://live-proxy:8080"]

        call_count = 0
        async def mock_get(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            resp = MagicMock()
            if call_count == 1:
                # Direct check returns 403
                resp.status_code = 403
            else:
                resp.status_code = 200
                resp.text = html_tickets
            return resp

        with patch("httpx.AsyncClient.get", side_effect=mock_get):
            tickets = await scrape_doctor_live(doctor_id="101")
            assert len(tickets) > 0
            assert tickets[0]["id"] == "5555"
            mock_get_proxies.assert_awaited_once()


@pytest.mark.asyncio
async def test_live_single_doctor_refresh_in_db():
    """
    Verify refresh_doctor_live updates doctor tickets in database and expires vanished tickets.
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

        today = datetime.now().date()
        async with session_factory() as session:
            src = Source(id=1, name="19-я поликлиника", base_url="http://test")
            spec = Specialty(id=1, source_id=1, external_id="s1", name="Терапевт")
            doc = Doctor(id=1, specialty_id=1, external_id="doc101", full_name="Иванов И.И.")
            old_ticket = Ticket(id=8888, doctor_id=1, date=today + timedelta(days=1), time=time(10, 0), status="available")
            session.add_all([src, spec, doc, old_ticket])
            await session.commit()

        mock_scraped_tickets = [
            {"id": "9999", "date": (today + timedelta(days=2)).strftime("%Y-%m-%d"), "time": "12:00"}
        ]

        with patch("app.scraper.tasks.AsyncSessionLocal", new=session_factory), \
             patch("app.scraper.tasks.fetch_single_doctor_tickets", new_callable=AsyncMock) as mock_fetch:
            mock_fetch.return_value = mock_scraped_tickets

            # 1. Test live refresh via refresh_doctor_live
            res = await refresh_doctor_live("doc101")
            assert len(res) == 1
            assert res[0]["id"] == "9999"

            async with session_factory() as session:
                # New ticket added and available
                t_new = await session.get(Ticket, 9999)
                assert t_new is not None
                assert t_new.status == "available"

                # Old ticket not in fresh scrape -> booked
                t_old = await session.get(Ticket, 8888)
                assert t_old is not None
                assert t_old.status == "booked"

            # 2. Test live refresh via tasks.scrape_doctor_live (using internal id)
            from app.scraper.tasks import scrape_doctor_live as tasks_scrape_doctor_live
            res2 = await tasks_scrape_doctor_live(doc_id=1)
            assert len(res2) == 1
            assert res2[0]["id"] == "9999"
    finally:
        await engine.dispose()





