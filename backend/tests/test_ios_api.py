from datetime import datetime, timedelta, timezone

import pytest

from app.database import async_session
from app.models.car import DeviceSettings, FuelFill, ObdError, ServicePlan, StarSnap
from app.services import health


@pytest.mark.asyncio
async def test_registration_and_read_access(client):
    assert (await client.get("/auth/registration")).json() == {"available": True}
    for path in ("/api/dashboard", "/service-plan/plans"):
        assert (await client.get(path)).status_code == 401
    user = {"email": "owner@example.test", "username": "Owner", "password": "test-only"}
    assert (await client.post("/auth/register", json=user)).status_code == 200
    assert (await client.get("/auth/registration")).json() == {"available": False}
    assert (await client.post("/auth/register", json=user)).status_code == 403
    data = (await client.get("/api/dashboard")).json()
    assert data["car_name"] is None and data["latest"] is None
    assert data["start"] is None and data["obd_status"] == "Нет данных"
    assert (await client.get("/service-plan/plans")).json() == []


@pytest.mark.asyncio
async def test_dashboard_fields_and_plan_match_web(owner):
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=3)
    await owner.post("/settings/dashboard", json={"layout": "vehicle"})
    async with async_session() as db:
        db.add(StarSnap(car_id=1, ts=old, is_armed=True, fuel_percent=15, mileage_km=10000,
                        motohours_minutes=6050, motohours_source="native", battery_v=21,
                        battery_type="percent", lat=45, lon=75))
        db.add(DeviceSettings(car_id=1, fetched_at=now, obd_checked_at=now,
                              start_checked_at=now, start_success_at=now, r_start_battery_on=True,
                              r_start_battery=1170, r_start_cron_on=True))
        db.add(ObdError(car_id=1, code="P0171", first_seen=now, last_seen=now))
        db.add(ServicePlan(car_id=1, name="Масло", last_mileage_km=650, interval_km=10000))
        db.add(FuelFill(car_id=1, detected_at=now, status="done", volume_litres=20,
                        price_per_litre=50, total_cost=1000, telegram_question="private:1"))
        await health.record_error(db, "private error detail")

    response = await owner.get("/api/dashboard")
    data = response.json()
    assert data["layout"] == "vehicle" and data["freshness"]["state"] == "stale"
    assert data["collection_failed"] and data["collect_failed_at"]
    assert data["fuel"]["low"] and data["battery"]["unit"] == "%"
    assert data["current_mh"] == 6050 and data["engine_source"] == "native"
    assert data["obd_status"] == "Не удалось проверить" and data["obd_errors"][0]["code"] == "P0171"
    assert data["start"]["conditions"] == ["по напряжению АКБ 11.7 В", "по расписанию"]
    assert "private" not in response.text and "lat" not in data["latest"]
    assert data["fuel_totals"] == {"count": 1, "litres": 20, "cost": 1000}
    assert data["fuel_fills"][0]["total_cost"] == 1000
    plan = (await owner.get("/service-plan/plans")).json()[0]
    assert plan["nearest"] == data["service_plans"][0]["nearest"] == "650 км"
    assert plan["nearest"] in (await owner.get("/dashboard")).text
    assert plan["status"] in (await owner.get("/service-plan/page")).text
