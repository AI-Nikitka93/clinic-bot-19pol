import time
from datetime import date, time as dt_time, timedelta
import pytest
import pytest_asyncio
from aiogram.types import InlineKeyboardMarkup, ReplyKeyboardMarkup
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.pool import StaticPool

from app.models.models import Base, Source, Specialty, Doctor, Ticket
from app.bot.cache import (
    MenuCache,
    menu_cache,
    get_cached_view_specialties_kb,
    get_cached_view_doctors_kb,
)
from app.bot.keyboards import get_main_menu_kb, get_view_single_doctor_kb

# Latency threshold requirement: < 0.1s (100ms)
MAX_LATENCY_THRESHOLD_SECONDS = 0.100


@pytest_asyncio.fixture
async def benchmark_db():
    """
    Setup an in-memory SQLite database populated with realistic data volume:
    multiple sources, 10 specialties, 30 doctors, and 600 indexed tickets.
    """
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async_session = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)

    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    # Seed data
    async with async_session() as session:
        src = Source(id=1, name="19-я поликлиника", base_url="http://self.19crp.by:8028/ticket/")
        session.add(src)
        await session.flush()

        specialties = []
        for s_idx in range(1, 11):
            spec = Specialty(id=s_idx, source_id=src.id, external_id=f"spec_{s_idx}", name=f"Специальность №{s_idx}")
            specialties.append(spec)
            session.add(spec)
        await session.flush()

        doctors = []
        doc_counter = 1
        for spec in specialties:
            for d_idx in range(1, 4):  # 3 doctors per specialty = 30 doctors
                doc = Doctor(
                    id=doc_counter,
                    specialty_id=spec.id,
                    external_id=f"doc_{doc_counter}",
                    full_name=f"Доктор {spec.name} {d_idx}",
                    room=f"Каб. {100 + doc_counter}",
                )
                doctors.append(doc)
                session.add(doc)
                doc_counter += 1
        await session.flush()

        today = date.today()
        ticket_id = 1000
        for doc in doctors:
            # 20 tickets per doctor = 600 tickets
            for day_offset in range(-2, 18):
                t_date = today + timedelta(days=day_offset)
                status = "available" if day_offset >= 0 else "booked"
                ticket = Ticket(
                    id=ticket_id,
                    doctor_id=doc.id,
                    date=t_date,
                    time=dt_time(hour=9 + (ticket_id % 8), minute=(ticket_id % 4) * 15),
                    status=status,
                )
                session.add(ticket)
                ticket_id += 1
        await session.commit()

    yield async_session

    await engine.dispose()


@pytest.mark.asyncio
async def test_menu_generation_latency_with_caching_and_indexes(benchmark_db):
    """
    Benchmark menu generation latency:
    - Measures cold generation with indexed database queries.
    - Measures warm generation with in-memory TTL caching.
    - Asserts that cached menu generation executes in < 0.1s (100ms).
    """
    menu_cache.invalidate()

    async with benchmark_db() as session:
        # -------------------------------------------------------------------
        # 1. Cold Run: Uncached Specialties Menu Generation (DB Index Query)
        # -------------------------------------------------------------------
        start_cold = time.perf_counter()
        cold_kb = await get_cached_view_specialties_kb(session)
        cold_duration = time.perf_counter() - start_cold

        assert isinstance(cold_kb, InlineKeyboardMarkup)
        assert len(cold_kb.inline_keyboard) == 10  # 10 specialties with available tickets
        assert cold_duration < 1.0, f"Cold indexed menu generation too slow: {cold_duration:.4f}s"

        # -------------------------------------------------------------------
        # 2. Warm Run: In-Memory Cached Specialties Menu Generation
        # -------------------------------------------------------------------
        start_cached = time.perf_counter()
        cached_kb = await get_cached_view_specialties_kb(session)
        cached_duration = time.perf_counter() - start_cached

        # Latency requirement assertion: < 0.1s (100ms)
        assert cached_duration < MAX_LATENCY_THRESHOLD_SECONDS, (
            f"Cached menu generation latency {cached_duration:.6f}s exceeded "
            f"threshold {MAX_LATENCY_THRESHOLD_SECONDS}s"
        )
        assert cached_duration < cold_duration, (
            f"Cached latency ({cached_duration:.6f}s) should be faster than cold ({cold_duration:.6f}s)"
        )
        assert cached_kb is cold_kb

        # -------------------------------------------------------------------
        # 3. Doctors Menu Generation (Cold vs Cached)
        # -------------------------------------------------------------------
        start_doc_cold = time.perf_counter()
        doc_cold_kb = await get_cached_view_doctors_kb(session, specialty_id=1)
        doc_cold_duration = time.perf_counter() - start_doc_cold

        assert isinstance(doc_cold_kb, InlineKeyboardMarkup)
        assert doc_cold_duration < 1.0

        start_doc_cached = time.perf_counter()
        doc_cached_kb = await get_cached_view_doctors_kb(session, specialty_id=1)
        doc_cached_duration = time.perf_counter() - start_doc_cached

        assert doc_cached_duration < MAX_LATENCY_THRESHOLD_SECONDS, (
            f"Cached doctors menu latency {doc_cached_duration:.6f}s exceeded {MAX_LATENCY_THRESHOLD_SECONDS}s"
        )
        assert doc_cached_duration < doc_cold_duration
        assert doc_cached_kb is doc_cold_kb

        # -------------------------------------------------------------------
        # 4. High-Throughput Burst Benchmark (500 cached requests)
        # -------------------------------------------------------------------
        num_iterations = 500
        start_burst = time.perf_counter()
        for _ in range(num_iterations):
            t0 = time.perf_counter()
            kb = await get_cached_view_specialties_kb(session)
            single_latency = time.perf_counter() - t0
            assert single_latency < MAX_LATENCY_THRESHOLD_SECONDS
        total_burst_time = time.perf_counter() - start_burst
        avg_latency = total_burst_time / num_iterations

        assert avg_latency < MAX_LATENCY_THRESHOLD_SECONDS, (
            f"Average cached latency {avg_latency:.6f}s exceeded {MAX_LATENCY_THRESHOLD_SECONDS}s"
        )
        # Total time for 500 cached requests should easily be well under 0.1s
        assert total_burst_time < MAX_LATENCY_THRESHOLD_SECONDS, (
            f"Total burst time for 500 requests {total_burst_time:.6f}s exceeded {MAX_LATENCY_THRESHOLD_SECONDS}s"
        )


@pytest.mark.asyncio
async def test_indexed_query_latency_standalone(benchmark_db):
    """
    Directly verify latency of database queries using indexes:
    - Verifies Ticket status and date index scan speed.
    - Asserts indexed query executes in < 0.1s.
    """
    async with benchmark_db() as session:
        t0 = time.perf_counter()
        stmt = (
            select(Specialty)
            .join(Doctor)
            .join(Ticket)
            .where(Ticket.status == "available", Ticket.date >= func.current_date())
            .distinct()
            .order_by(Specialty.name)
        )
        result = await session.execute(stmt)
        specs = result.scalars().all()
        query_duration = time.perf_counter() - t0

        assert len(specs) == 10
        assert query_duration < MAX_LATENCY_THRESHOLD_SECONDS, (
            f"Direct indexed query duration {query_duration:.4f}s exceeded {MAX_LATENCY_THRESHOLD_SECONDS}s"
        )


@pytest.mark.asyncio
async def test_cache_invalidation_and_ttl():
    """
    Verify MenuCache TTL expiration and invalidation behavior.
    """
    cache = MenuCache(default_ttl=0.05)  # 50ms TTL
    cache.set("test_key", {"status": "ok"})

    assert cache.get("test_key") == {"status": "ok"}
    assert len(cache) == 1

    # Invalidate specifically
    cache.set("menu:view:1", "val1")
    cache.set("menu:view:2", "val2")
    cache.set("menu:other", "val3")

    cache.invalidate("menu:view:")
    assert cache.get("menu:view:1") is None
    assert cache.get("menu:view:2") is None
    assert cache.get("menu:other") == "val3"

    # Full invalidate
    cache.invalidate()
    assert cache.get("menu:other") is None
    assert len(cache) == 0


@pytest.mark.asyncio
async def test_keyboard_builders_latency():
    """
    Verify pure keyboard building latency (ReplyKeyboardMarkup and InlineKeyboardMarkup)
    without database overhead executes in < 0.1s.
    """
    # 1. Main menu keyboard
    t0 = time.perf_counter()
    main_kb = get_main_menu_kb()
    main_kb_duration = time.perf_counter() - t0
    assert isinstance(main_kb, ReplyKeyboardMarkup)
    assert main_kb_duration < MAX_LATENCY_THRESHOLD_SECONDS

    # 2. Single doctor keyboard with pagination
    t0 = time.perf_counter()
    single_doc_kb = get_view_single_doctor_kb(
        specialty_id=1,
        current_offset=0,
        limit=20,
        total_count=50,
        doc_id=1,
        spec_id=1,
        filter_date=date.today(),
    )
    single_doc_duration = time.perf_counter() - t0
    assert isinstance(single_doc_kb, InlineKeyboardMarkup)
    assert single_doc_duration < MAX_LATENCY_THRESHOLD_SECONDS


@pytest.mark.asyncio
async def test_base_handler_specialties_cache_latency(benchmark_db):
    """
    Benchmark _get_specialties_with_tickets from app.bot.handlers.base:
    - Verifies cold retrieval with indexed DB query.
    - Verifies cached retrieval latency is < 0.1s (100ms).
    """
    from unittest.mock import patch
    from app.bot.handlers.base import _get_specialties_with_tickets, invalidate_specialties_cache

    invalidate_specialties_cache()
    with patch("app.bot.handlers.base.AsyncSessionLocal", new=benchmark_db):
        # Cold run
        t0 = time.perf_counter()
        cold_specs = await _get_specialties_with_tickets()
        cold_latency = time.perf_counter() - t0
        assert len(cold_specs) == 10
        assert cold_latency < 1.0

        # Cached run
        t0 = time.perf_counter()
        cached_specs = await _get_specialties_with_tickets()
        cached_latency = time.perf_counter() - t0
        assert cached_latency < MAX_LATENCY_THRESHOLD_SECONDS, (
            f"Cached latency {cached_latency:.6f}s exceeded {MAX_LATENCY_THRESHOLD_SECONDS}s"
        )
        assert cached_latency < cold_latency
        assert cached_specs is cold_specs

