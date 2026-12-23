"""Моточасы из журнала событий: точка отсчёта, сессии и накопительный счётчик."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models.car import Car, EngineSession, StarSnap
from app.services import enginetime

START = 1037   # Двигатель запущен
STOP = 1042    # Двигатель остановлен


def _now():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _ts(moment):
    """Наивный UTC → unix-секунды (обычный .timestamp() посчитал бы локальное время)."""
    return int(moment.replace(tzinfo=timezone.utc).timestamp())


def _events(*pairs):
    return [{"type": code, "timestamp": ts} for ts, code in pairs]


def test_sessions_pair_start_and_stop():
    events = _events((1000, START), (1300, STOP), (2000, START), (2300, STOP))
    assert enginetime.sessions_from_events(events) == [(1000, 1300), (2000, 2300)]


def test_sessions_are_order_independent_and_skip_repeats():
    """Журнал приходит от новых к старым; повторные «запущен» не плодят сессии."""
    events = _events(
        (2300, STOP), (2000, START), (2100, 601), (1700, STOP),
        (1300, STOP), (1000, START), (1000, 1040),
    )
    assert enginetime.sessions_from_events(events) == [(1000, 1300), (2000, 2300)]


def test_stop_without_start_is_ignored_and_open_session_kept():
    events = _events((500, STOP), (1000, START))
    assert enginetime.sessions_from_events(events) == [(1000, None)]


def test_cumulative_counts_closed_and_open_sessions():
    now = _now()
    rows = [
        EngineSession(car_id=1, started_at=now - timedelta(hours=4),
                      ended_at=now - timedelta(hours=3, minutes=30)),
        EngineSession(car_id=1, started_at=now - timedelta(hours=1), ended_at=None),
    ]
    assert round(enginetime.Cumulative(rows, now).at(now)) == 90  # 30 мин + 60 мин открытой


def test_cumulative_stops_at_snapshot_time():
    """Снимок двухчасовой давности не должен получать сегодняшнюю наработку."""
    now = _now()
    row = EngineSession(car_id=1, started_at=now - timedelta(hours=5),
                        ended_at=now - timedelta(hours=3))
    assert enginetime.Cumulative([row], now).at(now - timedelta(hours=4)) == 60


@pytest.mark.asyncio
async def test_baseline_is_first_snapshot_with_mileage(owner):
    """Считаем от появления машины в Carp, а не от «последних 30 дней»."""
    from app.database import async_session

    first = (_now() - timedelta(days=2)).replace(microsecond=0)
    async with async_session() as db:
        car = await db.get(Car, 1)
        db.add(StarSnap(car_id=1, ts=first, mileage_km=57000))
        db.add(StarSnap(car_id=1, ts=_now() - timedelta(hours=1), mileage_km=57303))
        await db.commit()

        assert await enginetime.baseline(db, car) == first
        # Дата фиксируется: новые снимки её не сдвигают.
        db.add(StarSnap(car_id=1, ts=_now(), mileage_km=57310))
        await db.commit()
        assert await enginetime.baseline(db, car) == first


@pytest.mark.asyncio
async def test_baseline_is_capped_by_journal_depth(owner):
    """При первой загрузке запрашиваем до 30 дней."""
    from app.database import async_session

    async with async_session() as db:
        car = await db.get(Car, 1)
        db.add(StarSnap(car_id=1, ts=_now() - timedelta(days=90), mileage_km=50000))
        await db.commit()

        moment = await enginetime.baseline(db, car)
        expected = _now() - timedelta(days=enginetime.JOURNAL_DAYS)
        assert abs((moment - expected).total_seconds()) < 120


class FakeClient:
    def __init__(self, events):
        self.events = events
        self.windows = []

    async def get_events(self, device_id, period_start, period_end):
        self.windows.append((period_start, period_end))
        return self.events


@pytest.mark.asyncio
async def test_sync_is_idempotent_and_closes_open_session(owner):
    from app.database import async_session

    async with async_session() as db:
        car = await db.get(Car, 1)
        db.add(StarSnap(car_id=1, ts=_now() - timedelta(hours=6), mileage_km=57000))
        await db.commit()

        base = _ts(_now() - timedelta(hours=5))
        client = FakeClient(_events((base, START), (base + 1800, STOP)))

        assert await enginetime.sync_sessions(db, client, car) == (1, 0)
        # Повторный разбор того же окна не создаёт дублей.
        assert await enginetime.sync_sessions(db, client, car) == (0, 0)
        assert await enginetime.cumulative_minutes(db, car.id) == 30

        # Журнал догнал остановку уже открытой сессии.
        client.events = _events((base, START), (base + 3600, STOP))
        assert await enginetime.sync_sessions(db, client, car) == (1, 0)
        assert await enginetime.cumulative_minutes(db, car.id) == 60


@pytest.mark.asyncio
async def test_sessions_before_baseline_are_dropped_and_trimmed(owner):
    """Прежняя версия считала от «последних 30 дней» — лишнее надо убрать."""
    from app.database import async_session

    first_record = (_now() - timedelta(days=2)).replace(microsecond=0)
    old_start = first_record - timedelta(days=20)
    async with async_session() as db:
        car = await db.get(Car, 1)
        db.add(StarSnap(car_id=1, ts=first_record, mileage_km=57000))
        db.add(EngineSession(car_id=1, started_at=old_start,
                             ended_at=old_start + timedelta(hours=5)))
        await db.commit()

        # «Запущен» до точки отсчёта, «остановлен» после: сессия обрезается.
        client = FakeClient(_events(
            (_ts(first_record - timedelta(hours=1)), START),
            (_ts(first_record + timedelta(hours=1)), STOP),
        ))
        changed, removed = await enginetime.sync_sessions(db, client, car)
        assert (changed, removed) == (1, 1)
        assert await enginetime.cumulative_minutes(db, car.id) == 60

        rows = (await db.execute(select(EngineSession))).scalars().all()
        assert len(rows) == 1
        assert enginetime.utc_naive(rows[0].started_at) == first_record


@pytest.mark.asyncio
async def test_recompute_fills_and_nulls_snapshots(owner):
    from app.database import async_session

    first = (_now() - timedelta(hours=4)).replace(microsecond=0)
    async with async_session() as db:
        db.add(EngineSession(car_id=1, started_at=first, ended_at=first + timedelta(minutes=40)))
        db.add(StarSnap(car_id=1, ts=first - timedelta(hours=1), mileage_km=1))   # до сессий
        db.add(StarSnap(car_id=1, ts=first + timedelta(minutes=20), mileage_km=2))
        db.add(StarSnap(car_id=1, ts=first + timedelta(hours=2), mileage_km=3,
                        motohours_minutes=9999, motohours_source="events"))                                   # завышено
        await db.commit()

    async with async_session() as db:
        assert await enginetime.recompute_snapshots(db, 1) == 2
        rows = (await db.execute(select(StarSnap).order_by(StarSnap.ts))).scalars().all()
        assert rows[0].motohours_minutes is None
        assert rows[1].motohours_minutes == 20
        assert rows[2].motohours_minutes == 40
        # Повторный прогон ничего не меняет.
        assert await enginetime.recompute_snapshots(db, 1) == 0


@pytest.mark.asyncio
async def test_native_counter_survives_fallback_and_late_stop(owner):
    from unittest.mock import AsyncMock
    from app.database import async_session
    from app.services.collection import collect_and_store

    client = AsyncMock()
    client.get_obd_errors.return_value = []
    t = _ts(_now() - timedelta(hours=4))
    async with async_session() as db:
        car = await db.get(Car, 1)

        async def collect(offset, native):
            client.get_device_data.return_value = {
                "obd": {"ts": t + offset, "mileage": 12000}, "state": {"motohrs": native}}
            await collect_and_store(client, db, car)

        await collect(0, 6000)
        assert "Счётчик StarLine" in (await owner.get("/dashboard")).text
        client.get_events.return_value = _events((t + 60, START))
        await collect(3600, None)
        assert "из них автозапуск: 0 ч 0 мин" in (await owner.get("/dashboard")).text
        client.get_events.return_value = _events((t + 60, START), (t + 660, STOP))
        await collect(7200, None)
        await collect(7200, None)
        await collect(10800, 6020)
        rows = (await db.scalars(select(StarSnap).order_by(StarSnap.ts))).all()
        assert [r.motohours_minutes for r in rows] == [6000, 6010, 6010, 6020]
        assert [r.motohours_native for r in rows] == [6000, None, None, 6020]
        assert rows[1].motohours_calculated == 10
        assert rows[1].motohours_source == "events"
        assert rows[3].motohours_source == "native"


@pytest.mark.asyncio
async def test_recompute_beyond_20000_preserves_legacy(owner):
    from app.database import async_session
    from sqlalchemy import insert

    base = _now() - timedelta(days=20)
    async with async_session() as db:
        db.add(StarSnap(car_id=1, ts=base, motohours_minutes=300, motohours_source="unknown"))
        db.add(EngineSession(car_id=1, started_at=base, ended_at=base + timedelta(hours=1)))
        await db.flush()
        await db.execute(insert(StarSnap), [
            dict(car_id=1, ts=base + timedelta(minutes=i)) for i in range(1, 20002)
        ])
        await db.commit()
        await enginetime.recompute_snapshots(db, 1)
        assert await db.scalar(select(StarSnap.motohours_minutes).order_by(StarSnap.ts)) == 300
        assert await db.scalar(select(StarSnap.motohours_minutes).order_by(StarSnap.ts.desc())) == 360


@pytest.mark.asyncio
async def test_first_native_after_event_history_keeps_service_scale(owner):
    from unittest.mock import AsyncMock
    from app.database import async_session
    from app.services.collection import collect_and_store

    client = AsyncMock()
    client.get_obd_errors.return_value = []
    t = _ts(_now() - timedelta(hours=5))
    client.get_events.return_value = _events((t + 60, START), (t + 660, STOP))
    async with async_session() as db:
        car = await db.get(Car, 1)
        db.add(StarSnap(car_id=1, ts=enginetime._ts_to_dt(t), mileage_km=100))
        await db.commit()
        for hour, native in enumerate([None, 6000, 6030], start=1):
            client.get_device_data.return_value = {
                "obd": {"ts": t + hour * 3600, "mileage": 110}, "state": {"motohrs": native}}
            await collect_and_store(client, db, car)
        await enginetime.recompute_snapshots(db, 1)
        rows = (await db.scalars(select(StarSnap).order_by(StarSnap.ts))).all()
        assert [r.motohours_native for r in rows] == [None, None, 6000, 6030]
        assert [r.motohours_minutes for r in rows] == [None, 10, 10, 40]


def test_s96_autostart_needs_confirmation_and_ends_before_driver_restart():
    events = _events(
        (100, 1040), (108, START), (420, 1406), (422, STOP),
        (430, 1065), (432, START), (700, STOP),
        (800, 1040), (805, 1041), (820, START), (950, STOP),
        (960, 1040), (1120, START), (1200, STOP), (1300, 1040),
    )
    runs = enginetime.engine_runs(reversed(events))
    assert [(run.autostart_at, run.end) for run in runs] == [
        (108, 422), (None, 700), (None, 950), (None, 1200)]
    assert runs[0].start == 100 and runs[0].start_event == 1040


@pytest.mark.asyncio
@pytest.mark.parametrize("layout", ["cards", "vehicle"])
async def test_autostart_dashboard_sums_confirmed_seconds_once(owner, layout):
    from app.database import async_session

    await owner.post("/settings/dashboard", json={"layout": layout})
    t = _ts(_now() - timedelta(hours=4))
    client = FakeClient(_events(
        (t, 1040), (t + 8, START), (t + 1028, STOP),
        (t + 1040, START), (t + 1800, STOP),
        (t + 1900, 615), (t + 1900, START), (t + 1920, 623),
        (t + 2000, 617), (t + 2000, 617), (t + 2020, STOP),
        (t + 2100, 605), (t + 2101, START),
    ))
    async with async_session() as db:
        car = await db.get(Car, 1)
        db.add(StarSnap(car_id=1, ts=enginetime._ts_to_dt(t - 1), mileage_km=100))
        db.add(StarSnap(car_id=1, ts=enginetime._ts_to_dt(t + 4800), mileage_km=110))
        await db.commit()
        await enginetime.sync_sessions(db, client, car)
        assert await enginetime.sync_sessions(db, client, car) == (0, 0)
        await db.commit()
        html = (await owner.get("/dashboard")).text
        assert "Журнал событий StarLine" not in html
        assert "из них автозапуск: 1 ч 3 мин" in html
        client.events.append({"type": STOP, "timestamp": t + 2160})
        await enginetime.sync_sessions(db, client, car)
        await db.commit()
        assert "из них автозапуск: 0 ч 19 мин" in (await owner.get("/dashboard")).text


@pytest.mark.asyncio
async def test_autostart_backfill_preserves_existing_hours_and_retries(owner):
    from app.database import async_session
    from app.models.car import AppState
    from app.services.starline import StarLineError

    now = _now().replace(microsecond=0)
    first = now - timedelta(days=40)
    last = now - timedelta(hours=1)
    t, u = _ts(first), _ts(last)

    class History(FakeClient):
        unavailable = True

        async def get_events(self, device_id, period_start, period_end):
            if self.unavailable and period_start <= t:
                raise StarLineError("Недоступно")
            events = await super().get_events(device_id, period_start, period_end)
            return [e for e in events if period_start <= e["timestamp"] <= period_end]

    client = History(_events((t, 1040), (t + 8, START), (t + 608, STOP),
                             (u, START), (u + 100, STOP)))
    async with async_session() as db:
        car = await db.get(Car, 1)
        db.add(AppState(key="engine_baseline_1", value=first.isoformat()))
        db.add(EngineSession(car_id=1, started_at=first, ended_at=first + timedelta(seconds=608)))
        db.add(EngineSession(car_id=1, started_at=last, ended_at=last + timedelta(seconds=100)))
        snap = StarSnap(car_id=1, ts=now, mileage_km=10, motohours_minutes=123, motohours_source="events")
        db.add(snap)
        await db.commit()
        assert await enginetime.sync_sessions(db, client, car, now) == (0, 0)
        assert await enginetime.autostart_minutes(db, 1, now) is None
        client.unavailable = False
        assert await enginetime.sync_sessions(db, client, car, now) == (0, 0)
        assert await enginetime.autostart_minutes(db, 1, now) == 10
        client.windows.clear()
        await enginetime.sync_sessions(db, client, car, now)
        assert len(client.windows) == 1
        await db.refresh(snap)
        assert snap.motohours_minutes == 123


@pytest.mark.asyncio
async def test_delayed_autostart_marker_does_not_duplicate_session(owner):
    from app.database import async_session

    now = _now().replace(microsecond=0)
    t = _ts(now) - 3600
    client = FakeClient(_events((t + 8, START), (t + 608, STOP)))
    async with async_session() as db:
        car = await db.get(Car, 1)
        assert await enginetime.sync_sessions(db, client, car, now) == (1, 0)
        assert await enginetime.autostart_minutes(db, 1, now) == 0
        client.events += _events((t, 1040))
        assert await enginetime.sync_sessions(db, client, car, now) == (0, 0)
        client.events.pop()
        assert await enginetime.sync_sessions(db, client, car, now) == (0, 0)
        assert await enginetime.autostart_minutes(db, 1, now) == 10
        assert await enginetime.cumulative_minutes(db, 1, now) == 10
