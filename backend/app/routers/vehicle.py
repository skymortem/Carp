"""Детали показаний iOS. Читаем только историю владельца, без опроса машины."""
from datetime import timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models.car import Car, EngineSession, StarSnap
from app.models.user import User
from app.services.auth import get_current_user_from_cookie
from app.services.freshness import naive_utcnow
from app.services.telemetry import describe_battery, describe_fuel, estimate_range

router = APIRouter(tags=["vehicle"])


@router.get("/api/vehicle/history")
async def history(db: AsyncSession = Depends(get_db), user: User = Depends(get_current_user_from_cookie)):
    car_id = await db.scalar(select(Car.id).where(Car.user_id == user.id).limit(1))
    if car_id is None:
        raise HTTPException(404, "Машина не найдена")
    now = naive_utcnow()
    since = now - timedelta(days=30)
    rows = (await db.execute(select(
        StarSnap.ts, StarSnap.mileage_km, StarSnap.fuel_litres, StarSnap.fuel_percent,
        StarSnap.battery_v, StarSnap.battery_type, StarSnap.etemperature, StarSnap.is_armed
    ).where(StarSnap.car_id == car_id, StarSnap.ts.between(since, now))
        .order_by(StarSnap.ts, StarSnap.id))).all()

    # Первый известный статус служит точкой отсчёта, а не событием постановки.
    armed = await db.scalar(select(StarSnap.is_armed).where(
        StarSnap.car_id == car_id, StarSnap.ts < since, StarSnap.is_armed.isnot(None)
    ).order_by(StarSnap.ts.desc(), StarSnap.id.desc()).limit(1))
    changes = []
    samples = []
    for row in rows:
        at = row.ts.replace(tzinfo=timezone.utc)
        if row.is_armed is not None:
            if armed is not None and row.is_armed != armed:
                changes.append(dict(at=at, armed=row.is_armed))
            armed = row.is_armed
        fuel = describe_fuel(row._mapping)
        battery = describe_battery(row.battery_v, row.battery_type)
        samples.append(dict(at=at, temperature=row.etemperature,
                            fuel=float(fuel["value"]) if fuel else None,
                            fuel_unit=fuel and fuel["unit"],
                            battery=battery and battery["value"],
                            battery_unit=battery and battery["unit"]))

    query = select(EngineSession).where(
        EngineSession.car_id == car_id, EngineSession.started_at <= now
    ).order_by(EngineSession.started_at.desc())
    runs = (await db.scalars(query.where(EngineSession.started_at >= since))).all()
    if not runs:
        # Для давно стоящей машины сохраняем дату последнего запуска.
        runs = (await db.scalars(query.limit(1))).all()
    sessions = [dict(
        start=(r.autostart_at or r.started_at).replace(tzinfo=timezone.utc),
        end=r.ended_at.replace(tzinfo=timezone.utc) if r.ended_at else None,
        automatic=True if r.autostart_at else (False if r.start_event is not None else None),
    ) for r in runs]
    return dict(samples=samples, changes=changes[::-1], sessions=sessions,
                since=since.replace(tzinfo=timezone.utc), estimate=estimate_range(rows))
