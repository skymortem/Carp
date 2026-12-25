from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.database import async_session
from app.models.car import Car, EngineSession, StarSnap
from app.services.collection import collect_and_store
from app.services.maintenance import plan_status
from app.services.telemetry import estimate_range

NOW = datetime(2026, 2, 28, 12, tzinfo=timezone.utc)
PATH = "/api/vehicle/history"


@pytest.mark.asyncio
async def test_history_private_and_empty(client):
    assert (await client.get(PATH)).status_code == 401
    await client.post("/auth/register", json={"email": "me@example.org", "username": "Owner", "password": "test-only"})
    assert (await client.get(PATH)).status_code == 404


@pytest.mark.asyncio
async def test_history_units_privacy_and_rearming(owner):
    now = datetime.now(timezone.utc)
    assert (await owner.get(PATH)).json()["samples"] == []
    async with async_session() as db:
        db.add(Car(id=2, user_id=1, name="Other"))
        db.add(StarSnap(car_id=2, ts=now, fuel_litres=99))
        db.add(EngineSession(car_id=2, started_at=now))
        old = now - timedelta(days=31)
        db.add(StarSnap(car_id=1, ts=old, is_armed=True))
        db.add(EngineSession(car_id=1, started_at=old, ended_at=old + timedelta(minutes=10)))
        db.add(StarSnap(car_id=1, ts=now, is_armed=False, fuel_percent=50, battery_v=66,
                        battery_type="volt", lat=11, lon=15))
        db.add(StarSnap(car_id=1, ts=now, is_armed=None, battery_v=19, battery_type="percent"))
        db.add(StarSnap(car_id=1, ts=now, is_armed=True, fuel_litres=30, battery_v=12.4))
        db.add(StarSnap(car_id=1, ts=now, is_armed=True, etemperature=78))
        await db.commit()
    data = (await owner.get(PATH)).json()
    samples = data["samples"]
    assert len(samples) == 4 and all("lat" not in p and "lon" not in p for p in samples)
    assert [p["battery_unit"] for p in samples] == ["%", "%", "В", None]
    assert [p["fuel_unit"] for p in samples] == ["%", None, "л", None]
    assert samples[-1]["temperature"] == 78
    assert [change["armed"] for change in data["changes"]] == [True, False]
    assert len(data["sessions"]) == 1 and data["sessions"][0]["automatic"] is None
    assert datetime.fromisoformat(data["sessions"][0]["start"]) == old


@pytest.mark.asyncio
async def test_native_counter_and_autostart_history(owner):
    ts = int(datetime.now(timezone.utc).timestamp())
    fake = AsyncMock()
    fake.get_obd_errors.return_value = []
    fake.get_device_data.return_value = {
        "obd": {"ts": ts, "mileage": 1000}, "state": {"motohrs": 9100, "ign": 1, "r_start": 1},
        "r_start": {"temp": {"has": True, "value": -10}},
    }
    fake.get_events.return_value = [{"timestamp": ts - 603, "type": 1040},
                                    {"timestamp": ts - 600, "type": 1037}]
    await owner.post("/settings/dashboard", json={"layout": "vehicle"})
    async with async_session() as db:
        db.add(StarSnap(car_id=1, ts=datetime.fromtimestamp(ts - 900, timezone.utc),
                        mileage_km=1000, motohours_native=9090, motohours_minutes=9090, motohours_source="native"))
        await db.commit()
        car = await db.get(Car, 1)
        await collect_and_store(fake, db, car)
        dash = (await owner.get("/api/dashboard")).json()
        assert dash["lights_until"] and dash["run_autostart"] and dash["start"]["active"] and dash["current_mh"] == 9100
        fake.get_events.return_value.append({"timestamp": ts, "type": 602})
        await collect_and_store(fake, db, car)
    runs = (await owner.get(PATH)).json()["sessions"]
    assert len(runs) == 1 and runs[0]["automatic"]
    assert datetime.fromisoformat(runs[0]["start"]).timestamp() == ts - 600
    assert datetime.fromisoformat(runs[0]["end"]).timestamp() == ts
    dash = (await owner.get("/api/dashboard")).json()
    assert not dash["lights_until"] and dash["current_mh"] == 9100


def test_range_requires_consistent_litres_and_excludes_fills():
    def point(km, litres):
        return StarSnap(ts=NOW + timedelta(minutes=km), mileage_km=km, fuel_litres=litres)
    rows = [point(0, 20), point(70, 13), point(90, 45)]
    assert estimate_range(rows) is None
    rows.append(point(140, 40))
    assert estimate_range(rows) == dict(km=400, per_hundred=10, distance=120)
    assert estimate_range(rows + [point(141, None)]) is None
    assert estimate_range([point(100, 50), point(5, 40), point(10000, 32)]) is None


def test_progress_handles_calendar_deadline_reset_and_overdue():
    plan = SimpleNamespace(last_date=NOW.replace(month=1, day=31), interval_months=1,
                           last_mileage_km=10000, interval_km=1000, last_motohours=6000, interval_motohours=10)
    p = plan_status(plan, 9999, 6300, NOW)
    assert [item["fraction"] for item in p["progress"]] == [None, .5, 1]
    assert p["nearest"] == p["progress"][2]["label"]
    plan.last_date = None
    p = plan_status(plan, 12000, None, NOW)
    assert [item["fraction"] for item in p["progress"]] == [1, None, None]


@pytest.mark.asyncio
async def test_bad_journal_does_not_block_native_snapshot(owner):
    from app.services.starline import StarLineError

    ts = int(datetime.now(timezone.utc).timestamp())
    fake = AsyncMock()
    fake.get_obd_errors.return_value = []
    fake.get_device_data.return_value = {"obd": {"ts": ts, "mileage": 1025}, "state": {"motohrs": 9200}}
    fake.get_events.side_effect = StarLineError("unavailable")
    async with async_session() as db:
        await collect_and_store(fake, db, await db.get(Car, 1))
    fake.get_events.assert_awaited_once()
    assert (await owner.get("/api/dashboard")).json()["current_mh"] == 9200
    assert (await owner.get(PATH)).json()["sessions"] == []
