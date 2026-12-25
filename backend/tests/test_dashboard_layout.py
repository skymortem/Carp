from datetime import datetime, timedelta, timezone

import pytest

from app.database import async_session
from app.models.car import StarSnap


@pytest.mark.asyncio
async def test_dashboard_layout_requires_login(client):
    response = await client.post('/settings/dashboard', json={'layout': 'vehicle'})
    assert response.status_code == 401


@pytest.mark.asyncio
async def test_dashboard_layout_round_trip(owner):
    assert 'value="cards" checked' in (await owner.get('/setup')).text
    classic = (await owner.get('/dashboard')).text
    assert 'class="metrics"' in classic and 'tiguan.webp' not in classic

    response = await owner.post('/settings/dashboard', json={'layout': 'vehicle'})
    assert response.status_code == 200
    invalid = await owner.post('/settings/dashboard', json={'layout': 'unknown'})
    assert invalid.status_code == 422

    await owner.post('/auth/logout')
    owner.cookies.clear()
    await owner.post('/auth/login', json={'email': 'owner@example.test', 'password': 'secret123'})
    assert 'value="vehicle" checked' in (await owner.get('/setup')).text
    html = (await owner.get('/dashboard')).text
    assert '/static/tiguan.webp' in html and '/static/vehicle.css' in html
    assert html.count('<strong>—</strong>') >= 3
    assert 'Моточасы' in html and 'Собрать сейчас' in html
    assert 'Ближайшее ТО' in html and 'Заправки' in html

    await owner.post('/settings/dashboard', json={'layout': 'cards'})
    assert 'tiguan.webp' not in (await owner.get('/dashboard')).text


@pytest.mark.asyncio
async def test_vehicle_uses_latest_telemetry_and_last_known_mileage(owner):
    await owner.post('/settings/dashboard', json={'layout': 'vehicle'})
    now = datetime.now(timezone.utc)
    async with async_session() as db:
        db.add(StarSnap(car_id=1, ts=now - timedelta(hours=1), mileage_km=123456,
                        fuel_litres=38, battery_v=12.6))
        db.add(StarSnap(car_id=1, ts=now, fuel_litres=0, fuel_percent=1,
                        battery_v=11.4, battery_type='volt'))
        await db.commit()
    html = (await owner.get('/dashboard')).text.replace('\u00a0', ' ')
    assert '123 456 <small>км</small>' in html
    assert '0 <small>л</small>' in html
    assert '11.4 <small>В</small>' in html and 'Низкое напряжение' in html

    async with async_session() as db:
        db.add(StarSnap(car_id=1, ts=now + timedelta(minutes=1), mileage_km=0,
                        fuel_percent=47, battery_v=22, battery_type='percent'))
        await db.commit()
    html = (await owner.get('/dashboard')).text
    assert '0 <small>км</small>' in html and '47 <small>%</small>' in html
    assert '22 <small>%</small>' in html and 'Низкий заряд' in html


@pytest.mark.asyncio
async def test_vehicle_before_connection_does_not_use_landing_examples(client):
    await client.post('/auth/register', json={
        'email': 'new@example.test', 'username': 'Owner', 'password': 'secret123',
    })
    await client.post('/settings/dashboard', json={'layout': 'vehicle'})
    html = (await client.get('/dashboard')).text
    assert 'Подключите StarLine' in html and 'tiguan.webp' in html
    assert 'pull-refresh.js' not in html and 'collect-now' not in html
    assert html.count('<strong>—</strong>') == 3
    client.cookies.clear()
    landing = (await client.get('/')).text
    assert '84 320 <small>км</small>' in landing and 'side-lines' not in landing


@pytest.mark.asyncio
@pytest.mark.parametrize('layout', ['cards', 'vehicle'])
async def test_fuel_warning_uses_displayed_unit(owner, layout):
    await owner.post('/settings/dashboard', json={'layout': layout})
    now = datetime.now(timezone.utc)
    async with async_session() as db:
        for i, (litres, percent, low) in enumerate([
            (None, None, False), (0, 40, True), (8, None, True), (8.1, 10, False),
            (None, 15, True), (None, 16, False), (-1, 101, False),
        ]):
            db.add(StarSnap(car_id=1, ts=now + timedelta(seconds=i),
                            fuel_litres=litres, fuel_percent=percent))
            await db.commit()
            html = (await owner.get('/dashboard')).text
            assert ('low-fuel' in html) == low
            assert ('Мало топлива' in html) == low


@pytest.mark.asyncio
async def test_headlights_require_recent_ignition_and_confirmed_run(owner, monkeypatch):
    from app.models.car import EngineSession
    from app.routers import dashboard
    from app.services import health

    await owner.post('/settings/dashboard', json={'layout': 'vehicle'})
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    monkeypatch.setattr(dashboard, 'naive_utcnow', lambda: now)

    async def lit():
        return 'class="headlights"' in (await owner.get('/dashboard')).text

    async with async_session() as db:
        snap = StarSnap(car_id=1, ts=now, engine_on=True)
        db.add(snap)
        await db.commit()
        assert not await lit()
        run = EngineSession(car_id=1, started_at=now - timedelta(hours=1), start_event=1040)
        db.add(run)
        await db.commit()
        assert not await lit()
        run.autostart_at = now - timedelta(minutes=59)
        await db.commit()
        assert await lit()
        for state in (False, None):
            snap.engine_on = state
            await db.commit()
            assert not await lit()
        snap.engine_on = True
        run.start_event, run.autostart_at = 601, None
        await db.commit()
        assert await lit()
        now += timedelta(minutes=10)
        assert not await lit()
        snap.ts = now
        run.ended_at = now
        await db.commit()
        assert not await lit()
        run.ended_at = None
        await health.record_error(db, "test")
        assert not await lit()
