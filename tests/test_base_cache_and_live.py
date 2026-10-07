import time
from datetime import date, time as dt_time, datetime, timezone, timedelta
from unittest.mock import AsyncMock, patch, MagicMock
import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool
from sqlalchemy import select

from app.models.models import Base, Source, Specialty, Doctor, Ticket
from app.bot.handlers.base import (
    _specialties_cache,
    invalidate_specialties_cache,
    _get_specialties_with_tickets,
    _maybe_refresh_doctor_live,
    _doctor_live_scrape_cooldown,
    menu_tickets,
    process_view_specialty,
    process_view_doctor,
    handle_talon_list,
)
from app.bot.callbacks import TalonListCB


@pytest_asyncio.fixture
async def base_test_db():
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Seed basic data
    async with session_factory() as session:
        src = Source(id=1, name="19-я поликлиника", base_url="http://self.19crp.by:8028/ticket/")
        spec = Specialty(id=1, source_id=1, external_id="1", name="Терапевт")
        doc = Doctor(id=1, specialty_id=1, external_id="101", full_name="Иванов И.И.")
        t_avail = Ticket(
            id=1001,
            doctor_id=1,
            date=date.today() + timedelta(days=1),
            time=dt_time(10, 0),
            status="available",
            last_seen_at=datetime.now(timezone.utc),
        )
        session.add_all([src, spec, doc, t_avail])
        await session.commit()

    yield session_factory
    await engine.dispose()


@pytest.mark.asyncio
async def test_specialties_cache_hit_and_invalidation(base_test_db):
    """
    Test in-memory cache for specialties:
    1. Cache miss populates _specialties_cache.
    2. Cache hit returns instantly (<1ms) without DB query.
    3. invalidate_specialties_cache resets the cache.
    """
    invalidate_specialties_cache()
    assert _specialties_cache["data"] is None
    assert _specialties_cache["expires_at"] == 0.0

    with patch("app.bot.handlers.base.AsyncSessionLocal", new=base_test_db):
        # 1. Cold call: Cache miss -> queries DB
        specs_cold = await _get_specialties_with_tickets()
        assert len(specs_cold) == 1
        assert specs_cold[0].name == "Терапевт"
        assert _specialties_cache["data"] is not None
        assert _specialties_cache["expires_at"] > time.time()

        # 2. Warm call: Cache hit -> must be < 1ms and return same object
        t0 = time.perf_counter()
        specs_warm = await _get_specialties_with_tickets()
        elapsed = time.perf_counter() - t0

        assert specs_warm is specs_cold
        assert elapsed < 0.001, f"Cache hit latency {elapsed:.6f}s exceeded 1ms"

        # 3. Invalidation: Resets cache
        invalidate_specialties_cache()
        assert _specialties_cache["data"] is None
        assert _specialties_cache["expires_at"] == 0.0


@pytest.mark.asyncio
async def test_doctor_live_scrape_trigger_when_no_tickets(base_test_db):
    """
    Test live on-demand refresh triggers scrape_doctor_live when no tickets exist.
    """
    _doctor_live_scrape_cooldown.clear()

    async with base_test_db() as session:
        # Create doctor without any tickets
        doc2 = Doctor(id=2, specialty_id=1, external_id="202", full_name="Петров П.П.")
        session.add(doc2)
        await session.commit()

    with patch("app.bot.handlers.base.AsyncSessionLocal", new=base_test_db), \
         patch("app.scraper.tasks.scrape_doctor_live", new_callable=AsyncMock) as mock_scrape:
        mock_scrape.return_value = []

        await _maybe_refresh_doctor_live(doc_id=2)
        assert mock_scrape.called
        assert mock_scrape.call_args[0][0] == 2


@pytest.mark.asyncio
async def test_doctor_live_scrape_trigger_when_stale(base_test_db):
    """
    Test live on-demand refresh triggers scrape_doctor_live when tickets are > 15 minutes old.
    """
    _doctor_live_scrape_cooldown.clear()

    async with base_test_db() as session:
        # Create doctor with ticket last seen 20 minutes ago
        doc3 = Doctor(id=3, specialty_id=1, external_id="303", full_name="Сидоров С.С.")
        stale_ticket = Ticket(
            id=3001,
            doctor_id=3,
            date=date.today() + timedelta(days=1),
            time=dt_time(11, 0),
            status="available",
            last_seen_at=datetime.now(timezone.utc) - timedelta(minutes=20),
        )
        session.add_all([doc3, stale_ticket])
        await session.commit()

    with patch("app.bot.handlers.base.AsyncSessionLocal", new=base_test_db), \
         patch("app.scraper.tasks.scrape_doctor_live", new_callable=AsyncMock) as mock_scrape:
        mock_scrape.return_value = []

        await _maybe_refresh_doctor_live(doc_id=3)
        assert mock_scrape.called
        assert mock_scrape.call_args[0][0] == 3


@pytest.mark.asyncio
async def test_doctor_live_scrape_skips_when_fresh(base_test_db):
    """
    Test live on-demand refresh does NOT trigger scrape_doctor_live when tickets are fresh (<15m).
    """
    _doctor_live_scrape_cooldown.clear()

    with patch("app.bot.handlers.base.AsyncSessionLocal", new=base_test_db), \
         patch("app.scraper.tasks.scrape_doctor_live", new_callable=AsyncMock) as mock_scrape:

        # Doctor 1 has ticket with last_seen_at = now
        await _maybe_refresh_doctor_live(doc_id=1)
        assert not mock_scrape.called


@pytest.mark.asyncio
async def test_menu_tickets_and_viewspec_back_served_from_cache(base_test_db):
    """
    Test menu_tickets and process_view_specialty('viewspec_back') serve buttons from cache.
    """
    invalidate_specialties_cache()

    with patch("app.bot.handlers.base.AsyncSessionLocal", new=base_test_db):
        # 1. First call to menu_tickets populates cache
        mock_msg = AsyncMock()
        mock_state = AsyncMock()
        await menu_tickets(mock_msg, mock_state)

        assert mock_msg.answer.called
        assert _specialties_cache["data"] is not None

        # 2. Back button in process_view_specialty uses cache
        mock_cb = AsyncMock()
        mock_cb.data = "viewspec_back"
        mock_cb.message = AsyncMock()

        # Measure latency of cached viewspec_back
        t0 = time.perf_counter()
        await process_view_specialty(mock_cb)
        duration = time.perf_counter() - t0

        assert mock_cb.message.edit_text.called
        assert duration < 0.05, f"viewspec_back took {duration:.4f}s, expected sub-100ms"
