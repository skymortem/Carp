from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from app.database import async_session
from app.models.car import Car, DeviceSettings, EngineSession, ObdError, ServicePlan, StarSnap
from app.services import collection


def summary(html):
    return html.split('class="car-summary"', 1)[1].split('</section>', 1)[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("layout", ["cards", "vehicle"])
async def test_summary_unknown_stale_and_disarmed(owner, layout):
    await owner.post("/settings/dashboard", json={"layout": layout})
    empty = summary((await owner.get("/dashboard")).text)
    assert empty.count("Нет данных") == 2 and "Настроить план ТО" in empty
    now = datetime.now(timezone.utc)
    async with async_session() as db:
        db.add(StarSnap(car_id=1, ts=now - timedelta(days=3), is_armed=True))
        db.add(EngineSession(car_id=1, started_at=now - timedelta(hours=3),
                             ended_at=now - timedelta(hours=1)))
        await db.commit()
        html = (await owner.get("/dashboard")).text
        assert "Была включена" in summary(html) and "Под охраной" not in summary(html)
        assert "Показания устарели" in html
        assert "Остановка двигателя" in summary(html)
        assert (now - timedelta(hours=1)).strftime("%d.%m.%Y %H:%M") in summary(html)

        db.add(StarSnap(car_id=1, ts=now, is_armed=False))
        await db.commit()
        html = (await owner.get("/dashboard")).text
        assert "Снята с охраны" in summary(html) and "car-warnings" not in html

        db.add(StarSnap(car_id=1, ts=now, is_armed=None))
        await db.commit()
        current = summary((await owner.get("/dashboard")).text)
        assert "Нет данных" in current and "Снята с охраны" not in current


@pytest.mark.asyncio
async def test_activity_and_rearming_with_unchanged_obd_time(owner):
    now = datetime.now(timezone.utc).replace(microsecond=0)
    ts = int(now.timestamp())
    client = AsyncMock()
    client.get_obd_errors.return_value = []
    async with async_session() as db:
        car = await db.get(Car, 1)
        for armed, activity in [(1, ts - 500), (0, ts - 400), (1, ts - 300),
                                (1, ts), (1, ts - 100), (1, ts + 86400), (1, "bad")]:
            client.get_device_data.return_value = {
                "obd": {"ts": ts - 600}, "state": {"arm": armed, "motohrs": 60},
                "activity_ts": activity,
            }
            await collection.collect_and_store(client, db, car)
        assert list(await db.scalars(select(StarSnap.is_armed).order_by(StarSnap.id))) == [True, False, True]
        await db.refresh(car)
        assert car.last_activity_at == now.replace(tzinfo=None)
    current = summary((await owner.get("/dashboard")).text)
    assert "Под охраной" in current and now.strftime("%d.%m.%Y %H:%M") in current


@pytest.mark.asyncio
async def test_summary_warnings_and_nearest_service(owner):
    now = datetime.now(timezone.utc)
    async with async_session() as db:
        db.add(StarSnap(car_id=1, ts=now, battery_v=21, battery_type="percent", mileage_km=9900))
        db.add(DeviceSettings(car_id=1, fetched_at=now, obd_checked_at=now))
        for code, active in [("P0171", True), ("P0000", False)]:
            db.add(ObdError(car_id=1, code=code, first_seen=now, last_seen=now, is_active=active))
        db.add(ServicePlan(car_id=1, name="Антифриз", interval_km=10000, last_mileage_km=500))
        oil = ServicePlan(car_id=1, name="Замена масла", interval_km=10000, last_mileage_km=0)
        db.add(oil)
        await db.commit()

        html = (await owner.get("/dashboard")).text
        assert "Замена масла" in summary(html) and "через 100 км" in summary(html)
        assert "Антифриз" not in summary(html) and 'href="/service-plan/page"' in summary(html)
        warnings = html.split('class="car-warnings"', 1)[1].split("</aside>", 1)[0]
        assert "Низкий заряд АКБ · 21 %" in warnings and "напряжение" not in warnings
        assert "P0171" in warnings and "P0000" not in warnings and "Не удалось проверить" in warnings
        assert "ТО требуется" not in warnings

        oil.interval_km = 9800
        await db.commit()
        html = (await owner.get("/dashboard")).text
        assert "пора" in summary(html) and "ТО требуется по пробегу" in html.split("</aside>")[0]
