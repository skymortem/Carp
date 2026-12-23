"""Полный цикл сбора, включая отказы и параллельный запуск."""
import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from app.config import settings
from app.database import async_session
from app.models.car import Car, FuelFill, StarSnap
from app.services import collection, fuel, scheduler, telegram


async def prepare(monkeypatch):
    now = datetime.now(timezone.utc)
    async with async_session() as db:
        db.add(StarSnap(car_id=1, ts=now - timedelta(hours=1), mileage_km=5, fuel_litres=10))
        await db.commit()
    fake = AsyncMock()
    fake.get_device_data.return_value = {"obd": {"ts": int(now.timestamp()), "fuel_litres": 35}}
    fake.get_obd_errors.return_value = []
    fake.get_events.return_value = []
    monkeypatch.setattr(telegram, "send_message", AsyncMock(return_value=77))
    monkeypatch.setattr(settings, "starline_app_id", "test")
    monkeypatch.setattr(scheduler, "configured_client", lambda: fake)
    monkeypatch.setattr("app.routers.starline.configured_client", lambda: fake)
    return fake


async def check_fill():
    async with async_session() as db:
        assert list(await db.scalars(select(StarSnap.fuel_litres).order_by(StarSnap.ts))) == [10, 35]
        assert list(await db.scalars(select(FuelFill.volume_litres))) == [25]
        assert (await db.scalar(select(FuelFill))).asked_at is not None


@pytest.mark.asyncio
async def test_bad_event_and_overlapping_collects(owner, monkeypatch):
    fake = await prepare(monkeypatch)
    fake.get_events.return_value = [{"type": 1037, "timestamp": "invalid"}]
    response, _ = await asyncio.gather(owner.post("/starline/fetch"), scheduler.collect_all_cars())
    assert response.status_code == 200
    fake.get_events.return_value = []
    await scheduler.collect_all_cars()
    await check_fill()
    telegram.send_message.assert_awaited_once()


@pytest.mark.asyncio
async def test_rollback_then_retry_and_redeliver(owner, monkeypatch):
    fake = await prepare(monkeypatch)
    fake.get_device_data.return_value["activity_ts"] = int(datetime.now(timezone.utc).timestamp())
    with monkeypatch.context() as patch:
        patch.setattr(fuel, "detect_fill", AsyncMock(side_effect=RuntimeError("fail")))
        async with async_session() as db:
            with pytest.raises(RuntimeError):
                await collection.collect_and_store(fake, db, await db.get(Car, 1))
    telegram.send_message.assert_not_awaited()
    async with async_session() as db:
        assert list(await db.scalars(select(StarSnap.fuel_litres))) == [10]
        assert (await db.get(Car, 1)).last_activity_at is None
    telegram.send_message.side_effect = [False, 77]
    for _ in range(3):
        await scheduler.collect_all_cars()
    await check_fill()
    assert telegram.send_message.await_count == 2
