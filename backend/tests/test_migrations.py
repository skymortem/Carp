"""Миграции: свежая база, база «до Alembic», повторный запуск."""
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.ext.asyncio import create_async_engine

import app.models.car  # noqa: F401  — регистрирует таблицы в Base.metadata
import app.models.user  # noqa: F401
from app.database import Base
from app.migrations import BASELINE_REVISION, run_migrations

HEAD = "0007_autostart"


def _async_url(tmp_path, name="fresh.db"):
    return f"sqlite+aiosqlite:///{tmp_path / name}"


def _sync_url(tmp_path, name="fresh.db"):
    return f"sqlite:///{tmp_path / name}"


async def _tables_and_revision(async_engine):
    async with async_engine.connect() as conn:
        tables = await conn.run_sync(lambda sync: set(inspect(sync).get_table_names()))
        revision = (await conn.execute(text("select version_num from alembic_version"))).scalar()
        indexes = await conn.run_sync(lambda sync: {i["name"] for i in inspect(sync).get_indexes("star_snaps")})
    return tables, revision, indexes


@pytest.mark.asyncio
async def test_fresh_database_is_created_by_migrations(tmp_path):
    url = _async_url(tmp_path)
    engine = create_async_engine(url)
    try:
        await run_migrations(database_url=url, db_engine=engine)
        tables, revision, indexes = await _tables_and_revision(engine)
    finally:
        await engine.dispose()

    assert {"users", "cars", "star_snaps", "service_plans", "service_logs", "alembic_version"} <= tables
    assert revision == HEAD
    # Композитный индекс добавляется уже миграцией 0002, а не базовой схемой.
    assert "ix_star_snaps_car_id_ts" in indexes


@pytest.mark.asyncio
async def test_legacy_database_is_stamped_and_keeps_data(tmp_path):
    """Установка, созданная create_all до Alembic: данные не должны пострадать."""
    sync_engine = create_engine(_sync_url(tmp_path, "legacy.db"))
    try:
        Base.metadata.create_all(sync_engine)
        with sync_engine.begin() as conn:
            conn.execute(text(
                "insert into users (id, email, username, hashed_password) "
                "values (1, 'owner@example.test', 'Owner', 'x')"
            ))
            conn.execute(text(
                "insert into cars (id, user_id, name, initial_odometer, initial_motohours) "
                "values (1, 1, 'Legacy car', 1000, 0)"
            ))
    finally:
        sync_engine.dispose()

    url = _async_url(tmp_path, "legacy.db")
    engine = create_async_engine(url)
    try:
        await run_migrations(database_url=url, db_engine=engine)
        tables, revision, indexes = await _tables_and_revision(engine)
        async with engine.connect() as conn:
            car_name = (await conn.execute(text("select name from cars where id = 1"))).scalar()
    finally:
        await engine.dispose()

    assert revision == HEAD
    assert "ix_star_snaps_car_id_ts" in indexes
    assert car_name == "Legacy car"


@pytest.mark.asyncio
async def test_migrations_are_idempotent(tmp_path):
    url = _async_url(tmp_path, "twice.db")
    engine = create_async_engine(url)
    try:
        await run_migrations(database_url=url, db_engine=engine)
        await run_migrations(database_url=url, db_engine=engine)
        _, revision, _ = await _tables_and_revision(engine)
    finally:
        await engine.dispose()
    assert revision == HEAD


def test_baseline_revision_constant_matches_history():
    """Защита от случайного переименования базовой ревизии: на неё ссылается stamp."""
    assert BASELINE_REVISION == "0001_baseline"


def test_activity_upgrade_keeps_history_without_guessing_device_time(tmp_path):
    from alembic import command
    from app.migrations import alembic_config

    config = alembic_config(_async_url(tmp_path))
    command.upgrade(config, "0005_history")
    engine = create_engine(_sync_url(tmp_path))
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO users (id,email,username,hashed_password) VALUES (1,'a','b','c')"))
        conn.execute(text("INSERT INTO cars (id,user_id,name) VALUES (1,1,'car')"))
        conn.execute(text("INSERT INTO star_snaps (car_id,ts,is_armed) VALUES (1,'2025-01-01',1)"))
        conn.execute(text("INSERT INTO engine_sessions (car_id,started_at,ended_at) "
                          "VALUES (1,'2025-01-01 12:00:00','2025-01-01 12:10:00')"))
    for revision in ("head", "0005_history", "head"):
        if revision == "head":
            command.upgrade(config, revision)
            command.check(config)
        else:
            command.downgrade(config, revision)
        with engine.connect() as conn:
            assert conn.execute(text("SELECT name, ts, is_armed FROM cars JOIN star_snaps "
                                     "ON cars.id = star_snaps.car_id")).one() == ("car", "2025-01-01", 1)
            assert conn.execute(text("SELECT started_at, ended_at FROM engine_sessions")).one() == (
                "2025-01-01 12:00:00", "2025-01-01 12:10:00")
            if revision == "head":
                assert conn.execute(text("SELECT last_activity_at FROM cars")).one() == (None,)
                assert conn.execute(text("SELECT start_event, autostart_at FROM engine_sessions")).one() == (
                    None, None)
    engine.dispose()


def test_upgrade_preserves_unknown_hours_and_restores_latest_service(tmp_path):
    from alembic import command
    from app.migrations import alembic_config

    config = alembic_config(_async_url(tmp_path))
    command.upgrade(config, "0004_engine_fuel")
    engine = create_engine(_sync_url(tmp_path))
    with engine.begin() as conn:
        for sql in [
            "INSERT INTO users (id,email,username,hashed_password) VALUES (1,'a','b','c')",
            "INSERT INTO cars (id,user_id,name) VALUES (1,1,'car')",
            "INSERT INTO star_snaps (car_id,ts,motohours_minutes) VALUES (1,'2025-01-01',6000)",
            "INSERT INTO service_plans (id,car_id,name,last_date) VALUES (1,1,'Oil','2025-01-01')",
            "INSERT INTO service_logs (car_id,plan_id,plan_name,done_at,mileage_km,motohours) "
            "VALUES (1,1,'Oil','2025-03-01',10000,6000)",
        ]:
            conn.execute(text(sql))
    command.upgrade(config, "head")
    command.check(config)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT motohours_minutes, motohours_native, motohours_source "
                                 "FROM star_snaps")).one() == (6000, None, "unknown")
        assert conn.execute(text("SELECT last_date, last_mileage_km, last_motohours "
                                 "FROM service_plans")).one() == ('2025-03-01', 10000, 6000)
    engine.dispose()
