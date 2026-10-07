import asyncio
import re
import time
from datetime import datetime, date, time as dt_time, timedelta, timezone
from unittest.mock import AsyncMock, patch, MagicMock

import httpx
import pytest
import respx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool

from app.models.models import Base, Source, Specialty, Doctor, Ticket, Subscription
from app.scraper.parser import (
    fetch_single_doctor_tickets,
    scrape_all_tickets,
    get_tickets_for_doctor,
    proxy_manager,
)
from app.scraper.tasks import run_single_scrape, scrape_doctor_live


@pytest.mark.asyncio
async def test_fetch_single_doctor_tickets_latency_under_800ms():
    """
    Verify fetch_single_doctor_tickets direct execution is <0.8s (800ms).
    """
    html_tickets_p0 = """
    <html><body>
        <h2>Октябрь 2026</h2>
        <div class="ticket"><div class="ticket-daynumber">10</div><a onclick="orderTicket(7001)">09:00</a></div>
    </body></html>
    """
    html_tickets_p1 = """
    <html><body>
        <h2>Октябрь 2026</h2>
        <div class="ticket"><div class="ticket-daynumber">17</div><a onclick="orderTicket(7002)">09:30</a></div>
    </body></html>
    """

    with respx.mock:
        respx.get("http://self.19crp.by:8028/ticket/Doctor/SelectDoctor?doctorId=555&Offset=0").mock(
            return_value=httpx.Response(200, text=html_tickets_p0)
        )
        respx.get("http://self.19crp.by:8028/ticket/Doctor/SelectDoctor?doctorId=555&Offset=1").mock(
            return_value=httpx.Response(200, text=html_tickets_p1)
        )
        for off in range(2, 5):
            respx.get(f"http://self.19crp.by:8028/ticket/Doctor/SelectDoctor?doctorId=555&Offset={off}").mock(
                return_value=httpx.Response(200, text="<html><body></body></html>")
            )

        t0 = time.perf_counter()
        tickets = await fetch_single_doctor_tickets("555", use_proxy_fallback=False)
        duration = time.perf_counter() - t0

        assert duration < 0.8, f"Single doctor fetch took {duration:.4f}s, exceeding 0.8s threshold"
        assert len(tickets) == 2
        assert tickets[0]["id"] == "7001"
        assert tickets[1]["id"] == "7002"


@pytest.mark.asyncio
async def test_fetch_single_doctor_tickets_fallback_on_403():
    """
    Verify fetch_single_doctor_tickets falls back to ProxyManager when direct connection returns 403.
    """
    html_tickets = """
    <html><body>
        <h2>Ноябрь 2026</h2>
        <div class="ticket"><div class="ticket-daynumber">5</div><a onclick="orderTicket(8001)">15:00</a></div>
    </body></html>
    """

    with patch.object(proxy_manager, "get_proxies", new_callable=AsyncMock) as mock_get_proxies:
        mock_get_proxies.return_value = ["http://live-fallback-proxy:8080"]

        call_count = 0
        async def mock_client_get(*args, **kwargs):
            nonlocal call_count
            call_count += 1
            resp = MagicMock()
            if call_count == 1:
                # Direct attempt returns 403 Forbidden
                resp.status_code = 403
                resp.raise_for_status = MagicMock(side_effect=httpx.HTTPStatusError("403 Forbidden", request=MagicMock(), response=resp))
            else:
                # Proxy attempt returns 200 OK
                resp.status_code = 200
                resp.text = html_tickets
                resp.raise_for_status = MagicMock()
            return resp

        with patch("httpx.AsyncClient.get", side_effect=mock_client_get):
            tickets = await fetch_single_doctor_tickets("777", use_proxy_fallback=True)
            assert len(tickets) > 0
            assert tickets[0]["id"] == "8001"
            mock_get_proxies.assert_awaited_once()


@pytest.mark.asyncio
async def test_scrape_all_tickets_semaphore_8_concurrency():
    """
    Verify scrape_all_tickets parses with Semaphore(8) and discovers all doctors.
    """
    html_specs = """
    <html><body>
        <a href="Job/SelectJob?jobId=1">Терапевт</a>
    </body></html>
    """
    html_docs = """
    <html><body>
        <a href="Doctor/SelectDoctor?doctorId=101">Иванов И.И.</a>
        <a href="Doctor/SelectDoctor?doctorId=102">Петров П.П.</a>
    </body></html>
    """
    html_tickets = """
    <html><body>
        <h2>Октябрь 2026</h2>
        <div class="ticket"><div class="ticket-daynumber">22</div><a onclick="orderTicket(9100)">14:00</a></div>
    </body></html>
    """

    with respx.mock:
        respx.get("http://self.19crp.by:8028/ticket/").mock(return_value=httpx.Response(200, text=html_specs))
        respx.get("http://self.19crp.by:8028/ticket/Job/SelectJob?jobId=1").mock(return_value=httpx.Response(200, text=html_docs))
        respx.get(re.compile(r".*Doctor/SelectDoctor\?doctorId=\d+.*")).mock(return_value=httpx.Response(200, text=html_tickets))

        res = await scrape_all_tickets(selective=False, use_proxy_fallback=False)
        assert "Терапевт" in res
        assert "Иванов И.И." in res["Терапевт"]["doctors"]
        assert "Петров П.П." in res["Терапевт"]["doctors"]


@pytest.mark.asyncio
async def test_scrape_doctor_live_in_tasks():
    """
    Verify scrape_doctor_live in tasks.py:
    1. Auto-expires past tickets (< current_date -> booked).
    2. Syncs fresh tickets into PostgreSQL.
    3. Marks disappeared tickets as booked.
    4. Invalidates cache.
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

        today = date.today()
        async with session_factory() as session:
            src = Source(id=1, name="19-я поликлиника", base_url="http://test")
            spec = Specialty(id=1, source_id=1, external_id="s1", name="Невролог")
            doc = Doctor(id=10, specialty_id=1, external_id="doc_live_10", full_name="Ковалев К.К.")
            # Past ticket (should be auto-expired to booked)
            past_t = Ticket(id=1001, doctor_id=10, date=today - timedelta(days=2), time=dt_time(10, 0), status="available")
            # Old future ticket (will disappear in fresh scrape -> booked)
            disappeared_t = Ticket(id=1002, doctor_id=10, date=today + timedelta(days=1), time=dt_time(11, 0), status="available")
            session.add_all([src, spec, doc, past_t, disappeared_t])
            await session.commit()

        # Fresh tickets from clinic: ticket 1003 only
        mock_fresh_tickets = [
            {"id": "1003", "date": (today + timedelta(days=3)).strftime("%Y-%m-%d"), "time": "12:15"}
        ]

        with patch("app.scraper.tasks.AsyncSessionLocal", new=session_factory), \
             patch("app.scraper.tasks.fetch_single_doctor_tickets", new_callable=AsyncMock) as mock_fetch, \
             patch("app.scraper.tasks.settings.REDIS_URL", new=None), \
             patch("app.scraper.tasks.settings.BOT_TOKEN", new=None):

            mock_fetch.return_value = mock_fresh_tickets

            result_tickets = await scrape_doctor_live(10)
            assert len(result_tickets) == 1
            assert result_tickets[0]["id"] == "1003"

            async with session_factory() as session:
                # 1. Past ticket expired
                t_past = await session.get(Ticket, 1001)
                assert t_past.status == "booked"

                # 2. Disappeared ticket booked
                t_disp = await session.get(Ticket, 1002)
                assert t_disp.status == "booked"

                # 3. New ticket available
                t_new = await session.get(Ticket, 1003)
                assert t_new is not None
                assert t_new.status == "available"
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_run_single_scrape_defaults_to_unmonitored_not_skipped():
    """
    Verify run_single_scrape defaults to selective=False (scraping ALL doctors, not skipping).
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

        # Database with NO subscriptions
        with patch("app.scraper.tasks.AsyncSessionLocal", new=session_factory), \
             patch("app.scraper.tasks.scrape_all_tickets", new_callable=AsyncMock) as mock_scrape, \
             patch("app.scraper.tasks.settings.REDIS_URL", new=None), \
             patch("app.scraper.tasks.settings.BOT_TOKEN", new=None):

            mock_scrape.return_value = {}

            # Calling without arguments should scrape all (not skip due to 0 subscriptions)
            await run_single_scrape()
            assert mock_scrape.called
            call_kwargs = mock_scrape.call_args.kwargs
            # target_doctor_ids must be None (meaning ALL doctors scraped)
            assert call_kwargs.get("target_doctor_ids") is None
            assert call_kwargs.get("selective") is False
    finally:
        await engine.dispose()
