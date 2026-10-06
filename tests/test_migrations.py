import sqlite3
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.models import (
    Doctor,
    HistoryLog,
    Source,
    Specialty,
    Subscription,
    Ticket,
    User,
)

HEAD_REVISION = "17f1821afd43"
REQUIRED_TABLES = {
    "users",
    "doctors",
    "specialties",
    "tickets",
    "subscriptions",
    "history_logs",
}


def _get_alembic_config(db_file: Path) -> Config:
    """Helper to initialize Alembic Config pointing to a test database."""
    ini_path = Path("alembic.ini")
    if not ini_path.exists():
        ini_path = Path(__file__).resolve().parent.parent / "alembic.ini"

    cfg = Config(str(ini_path))
    cfg.set_main_option(
        "sqlalchemy.url",
        f"sqlite+aiosqlite:///{db_file.as_posix()}",
    )
    return cfg


def test_alembic_migrations_apply_cleanly(tmp_path: Path):
    """Verify migrations apply cleanly from scratch on a fresh database."""
    db_file = tmp_path / "test_migration.db"
    alembic_cfg = Config("alembic.ini")
    alembic_cfg.set_main_option(
        "sqlalchemy.url",
        f"sqlite+aiosqlite:///{db_file.as_posix()}",
    )

    # 1. Run migrations up to head
    command.upgrade(alembic_cfg, "head")

    # 2. Verify schema via sync SQLAlchemy inspect
    sync_url = f"sqlite:///{db_file.as_posix()}"
    engine = create_engine(sync_url)
    try:
        insp = inspect(engine)
        table_names = set(insp.get_table_names())

        # Verify all required tables exist
        assert REQUIRED_TABLES.issubset(
            table_names
        ), f"Missing tables: {REQUIRED_TABLES - table_names}"
        assert "sources" in table_names
        assert "alembic_version" in table_names

        # Verify current head revision in alembic_version
        with engine.connect() as conn:
            current_rev = conn.execute(
                text("SELECT version_num FROM alembic_version")
            ).scalar()
            assert (
                current_rev == HEAD_REVISION
            ), f"Expected revision {HEAD_REVISION}, got {current_rev}"

        # Verify index 'ix_tickets_date_time_id' exists on tickets
        ticket_indexes = {idx["name"] for idx in insp.get_indexes("tickets")}
        assert (
            "ix_tickets_date_time_id" in ticket_indexes
        ), f"Missing index ix_tickets_date_time_id. Existing: {ticket_indexes}"
        assert "ix_ticket_doctor_status" in ticket_indexes
        assert "ix_tickets_doctor_id" in ticket_indexes
        assert "ix_tickets_status" in ticket_indexes
    finally:
        engine.dispose()

    # 3. Double-check verification via direct sqlite3 connection
    sqlite_conn = sqlite3.connect(db_file)
    try:
        cursor = sqlite_conn.cursor()
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
        sqlite_tables = {row[0] for row in cursor.fetchall()}
        assert REQUIRED_TABLES.issubset(sqlite_tables)

        cursor.execute("SELECT version_num FROM alembic_version")
        ver_row = cursor.fetchone()
        assert ver_row is not None and ver_row[0] == HEAD_REVISION

        cursor.execute("PRAGMA index_list('tickets')")
        pragma_indexes = {row[1] for row in cursor.fetchall()}
        assert "ix_tickets_date_time_id" in pragma_indexes
    finally:
        sqlite_conn.close()


def test_model_columns_match_migration_schema(tmp_path: Path):
    """Verify that all columns on SQLAlchemy ORM models match migration tables."""
    db_file = tmp_path / "test_migration_schema.db"
    alembic_cfg = _get_alembic_config(db_file)

    command.upgrade(alembic_cfg, "head")

    sync_url = f"sqlite:///{db_file.as_posix()}"
    engine = create_engine(sync_url)
    try:
        insp = inspect(engine)

        models = [
            User,
            Source,
            Specialty,
            Doctor,
            Ticket,
            Subscription,
            HistoryLog,
        ]

        for model in models:
            table_name = model.__tablename__
            db_columns = {col["name"]: col for col in insp.get_columns(table_name)}
            pk_constraint = insp.get_pk_constraint(table_name)
            pk_columns = set(pk_constraint.get("constrained_columns") or [])

            for model_col in model.__table__.columns:
                # Assert column exists in database table
                assert (
                    model_col.name in db_columns
                ), f"Column {model_col.name} on model {model.__name__} missing in table {table_name}"

                db_col = db_columns[model_col.name]

                # Assert primary key matches
                if model_col.primary_key:
                    assert (
                        model_col.name in pk_columns
                    ), f"Column {model_col.name} expected to be primary key in {table_name}"

                # Assert nullability constraint matches (unless primary key)
                if not model_col.primary_key:
                    assert (
                        db_col["nullable"] == model_col.nullable
                    ), f"Nullability mismatch for {table_name}.{model_col.name}: DB={db_col['nullable']}, Model={model_col.nullable}"
    finally:
        engine.dispose()


def test_alembic_downgrade_and_reupgrade_cycle(tmp_path: Path):
    """Verify downgrade to base cleanly drops tables and re-upgrade succeeds."""
    db_file = tmp_path / "test_downgrade_cycle.db"
    alembic_cfg = _get_alembic_config(db_file)

    # 1. Upgrade to head
    command.upgrade(alembic_cfg, "head")

    # 2. Downgrade to base
    command.downgrade(alembic_cfg, "base")

    sqlite_conn = sqlite3.connect(db_file)
    try:
        cursor = sqlite_conn.cursor()
        cursor.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name != 'sqlite_sequence'"
        )
        remaining_tables = {row[0] for row in cursor.fetchall()}
        # All application tables should be dropped, only alembic_version remains
        assert remaining_tables == {"alembic_version"}

        cursor.execute("SELECT version_num FROM alembic_version")
        rows = cursor.fetchall()
        assert len(rows) == 0
    finally:
        sqlite_conn.close()

    # 3. Re-upgrade to head
    command.upgrade(alembic_cfg, "head")

    sqlite_conn = sqlite3.connect(db_file)
    try:
        cursor = sqlite_conn.cursor()
        cursor.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name != 'sqlite_sequence'"
        )
        reupgraded_tables = {row[0] for row in cursor.fetchall()}
        assert REQUIRED_TABLES.issubset(reupgraded_tables)

        cursor.execute("SELECT version_num FROM alembic_version")
        ver_row = cursor.fetchone()
        assert ver_row is not None and ver_row[0] == HEAD_REVISION
    finally:
        sqlite_conn.close()


@pytest.mark.asyncio
async def test_async_crud_operations_on_migrated_schema(tmp_path: Path):
    """Verify async queries and foreign key constraints work on migrated database."""
    db_file = tmp_path / "test_async_crud.db"
    alembic_cfg = _get_alembic_config(db_file)
    command.upgrade(alembic_cfg, "head")

    async_url = f"sqlite+aiosqlite:///{db_file.as_posix()}"
    async_engine = create_async_engine(async_url)
    session_factory = async_sessionmaker(async_engine, expire_on_commit=False)

    async with session_factory() as session:
        # Create test source, specialty, doctor, ticket
        source = Source(name="Test Source", base_url="https://example.com", is_active=True)
        session.add(source)
        await session.flush()

        specialty = Specialty(source_id=source.id, external_id="spec_1", name="Терапевт")
        session.add(specialty)
        await session.flush()

        doctor = Doctor(
            specialty_id=specialty.id,
            external_id="doc_1",
            full_name="Иванов Иван Иванович",
            room="101",
        )
        session.add(doctor)
        await session.flush()

        from datetime import date, time
        ticket = Ticket(
            id=10001,
            doctor_id=doctor.id,
            date=date(2026, 10, 15),
            time=time(14, 30),
            status="available",
        )
        session.add(ticket)
        await session.commit()

        # Query back and verify
        result = await session.get(Ticket, ticket.id)
        assert result is not None
        assert result.doctor_id == doctor.id
        assert result.status == "available"

    await async_engine.dispose()
