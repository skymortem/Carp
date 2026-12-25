from datetime import timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy import and_, case, desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.models.user import User
from app.routers.settings import dashboard_layout
from app.models.car import Car, DeviceSettings, EngineSession, FuelFill, ObdError, StarSnap, ServicePlan
from app.services.auth import get_current_user_from_cookie, maybe_user
from app.services import enginetime, health
from app.services.freshness import describe_freshness, naive_utcnow
from app.services.maintenance import current_readings, format_hours, upcoming_services
from app.templating import render

router = APIRouter(tags=["pages"])


def last_activity(device_at, started_at, ended_at):
    """Учитываем события двигателя, даже если устройство не прислало activity_ts."""
    events = [(ended_at, "Остановка двигателя"), (started_at, "Запуск двигателя"),
              (device_at, "StarLine")]
    return max((e for e in events if e[0]), key=lambda e: e[0], default=None)


def diagnostic_status(checked, success):
    if checked is None:
        return "Нет данных"
    if checked != success:
        return "Не удалось проверить"
    if describe_freshness(success, max(30, settings.collect_interval_minutes))["state"] == "stale":
        return "Данные устарели"
    return None


def describe_fuel(latest):
    """Порог относится к отображаемой единице, ёмкость бака неизвестна."""
    if latest:
        litres = latest["fuel_litres"]
        percent = latest["fuel_percent"]
        if litres is not None and 0 <= litres < float("inf"):
            return {"value": f"{litres:g}", "unit": "л", "low": litres <= 8}
        if percent is not None and 0 <= percent <= 100:
            return {"value": f"{percent:g}", "unit": "%", "low": percent <= 15}
    return None


def describe_battery(raw_value, raw_type) -> Optional[dict]:
    """АКБ: StarLine отдаёт либо вольты, либо проценты.

    В ответах API встречается процент, помеченный как "volt" (например 66
    при battery_type=volt), поэтому решаем по величине: в 12-вольтовой сети
    не бывает больше ~20, всё выше — проценты.
    """
    if raw_value is None:
        return None
    try:
        value = float(raw_value)
    except (TypeError, ValueError):
        return None

    if str(raw_type or "").lower() == "percent" or value > 20:
        return {"value": int(round(value)), "unit": "%", "low": value < 30, "kind": "percent"}
    return {"value": round(value, 1), "unit": "В", "low": value < 11.8, "kind": "volt"}


@router.get("/", response_class=HTMLResponse)
async def index_page(
    request: Request,
    user: Optional[User] = Depends(maybe_user),
    db: AsyncSession = Depends(get_db),
):
    """Публичная главная: описание проекта и вход.

    Раньше для незалогиненного здесь был только экран входа — для
    репутационных списков (и для человека) это неотличимо от фишинговой
    страницы, поэтому у установки есть нормальное «лицо».
    """
    if user:
        return RedirectResponse(url="/dashboard", status_code=302)
    owner_exists = await db.scalar(select(User.id).limit(1)) is not None
    return HTMLResponse(render("index.html", request=request, owner_exists=owner_exists))


async def dashboard_context(
    user: User = Depends(get_current_user_from_cookie),
    layout: str = Depends(dashboard_layout),
    db: AsyncSession = Depends(get_db),
):
    """Дашборд: последние показания, свежесть сбора, план ТО."""
    result = await db.execute(select(Car).where(Car.user_id == user.id).limit(1))
    car = result.scalar_one_or_none()

    latest = None
    service_plans = []
    starline_connected = False
    current_km = current_mh = None
    freshness = None
    battery = None
    device_settings = None
    obd_errors = []
    fuel_fills = []
    fuel_totals = {"count": 0, "litres": 0.0, "cost": 0.0}
    collect_error = None
    autostart = None
    engine_source = None
    activity = None
    lights_until = None
    interval = max(30, settings.collect_interval_minutes)
    obd_status = start_status = "Нет данных"

    if car:
        # Дашборд показывает только текущее состояние, поэтому берём один
        # последний снимок. История (графики, таблицы по месяцам) — на /reports.
        newest = (await db.execute(
            select(StarSnap).where(StarSnap.car_id == car.id)
            .order_by(desc(StarSnap.ts), desc(StarSnap.id)).limit(1)
        )).scalars().first()
        latest = None if newest is None else {
            "id": newest.id,
            "ts": newest.ts.replace(tzinfo=timezone.utc).isoformat() if newest.ts else None,
            "mileage_km": newest.mileage_km,
            "fuel_litres": newest.fuel_litres,
            "fuel_percent": newest.fuel_percent,
            "speed_kmh": newest.speed_kmh,
            "is_moving": newest.is_moving,
            "engine_on": newest.engine_on,
            "is_armed": newest.is_armed,
            "gsm_lvl": newest.gsm_lvl,
            "battery_v": newest.battery_v,
            "battery_type": newest.battery_type,
            "outside_temp": newest.outside_temp,
            "ctemperature": newest.ctemperature,
            "etemperature": newest.etemperature,
            "motohours_minutes": newest.motohours_minutes,
            "lat": newest.lat,
            "lon": newest.lon,
            "created_at": newest.created_at.replace(tzinfo=timezone.utc).isoformat() if newest.created_at else None,
        }
        starline_connected = bool(car.starline_device_id)
        freshness = describe_freshness(newest.ts if newest else None, interval)
        collect_error = await health.last_error(db)
        started, ended = (await db.execute(
            select(func.max(EngineSession.started_at),
                   func.max(EngineSession.ended_at)).where(EngineSession.car_id == car.id)
        )).one()
        activity = last_activity(car.last_activity_at, started, ended)
        # state.ign сообщает только о зажигании. Нужен также подтверждённый
        # запуск без последующей остановки и недавний снимок.
        now = naive_utcnow()
        if (layout == "vehicle" and starline_connected and not collect_error
                and newest and newest.engine_on and started and (not ended or ended < started)
                and started <= newest.ts <= now < newest.ts + timedelta(minutes=10)):
            run = await db.scalar(select(EngineSession).where(
                EngineSession.car_id == car.id, EngineSession.started_at == started,
                EngineSession.ended_at.is_(None),
            ))
            if run and (run.start_event in enginetime.ENGINE_ON or
                        (run.autostart_at and run.autostart_at <= newest.ts)):
                lights_until = (newest.ts + timedelta(minutes=10)).replace(tzinfo=timezone.utc)

        engine_source, measured_at = (await db.execute(
            select(StarSnap.motohours_source, StarSnap.ts).where(
                StarSnap.car_id == car.id, StarSnap.motohours_minutes.isnot(None)
            ).order_by(StarSnap.ts.desc(), StarSnap.id.desc()).limit(1)
        )).first() or (None, None)
        if engine_source == "events":
            autostart = await enginetime.autostart_minutes(db, car.id, measured_at)
        battery = describe_battery(latest.get("battery_v"), latest.get("battery_type")) if latest else None

        device_settings = await db.scalar(
            select(DeviceSettings).where(DeviceSettings.car_id == car.id)
        )
        if device_settings:
            obd_status = diagnostic_status(device_settings.obd_checked_at, device_settings.obd_success_at)
            start_status = diagnostic_status(device_settings.start_checked_at, device_settings.start_success_at)
        obd_errors = (await db.execute(
            select(ObdError)
            .where(ObdError.car_id == car.id, ObdError.is_active.is_(True))
            .order_by(ObdError.first_seen)
        )).scalars().all()

        current_km, current_mh = await current_readings(db, car.id)
        plan_result = await db.execute(select(ServicePlan).where(ServicePlan.car_id == car.id))
        service_plans = upcoming_services(plan_result.scalars(), current_km, current_mh)

        fuel_fills = (await db.execute(
            select(FuelFill).where(FuelFill.car_id == car.id)
            .order_by(FuelFill.detected_at.desc()).limit(5)
        )).scalars().all()
        total_count, total_litres, total_cost = (await db.execute(
            select(func.count(FuelFill.id), func.sum(FuelFill.volume_litres), func.sum(FuelFill.total_cost))
            .where(FuelFill.car_id == car.id, FuelFill.status == "done")
        )).one()
        fuel_totals = {"count": total_count or 0, "litres": total_litres or 0.0, "cost": total_cost or 0.0}

    return dict(
        user=user, car=car, latest=latest, layout=layout,
        freshness=freshness, starline_connected=starline_connected,
        fuel=describe_fuel(latest), lights_until=lights_until,
        battery=battery, device_settings=device_settings, obd_errors=obd_errors,
        initial_motohours=getattr(car, "initial_motohours", 0) if car else 0,
        motohours_reset_at=getattr(car, "motohours_reset_at", None) if car else None,
        service_plans=service_plans, current_km=current_km, current_mh=current_mh,
        fuel_fills=fuel_fills, fuel_totals=fuel_totals, collect_error=collect_error,
        autostart_hours=format_hours(autostart), engine_source=engine_source, activity=activity,
        obd_status=obd_status, start_status=start_status,
        collect_interval_minutes=interval)


@router.get("/dashboard", response_class=HTMLResponse)
async def dashboard_page(request: Request, context: dict = Depends(dashboard_context)):
    return HTMLResponse(render("dashboard.html", request=request, **context))


def start_conditions(device):
    if not device or not device.start_success_at:
        return None
    conditions = []
    if device.r_start_temp_on:
        temp = device.r_start_temp
        conditions.append("по температуре" + (f" {temp} °C" if temp is not None else ""))
    if device.r_start_period_on:
        hours = device.r_start_period_h
        conditions.append(f"каждые {hours} ч" if hours else "по таймеру")
    if device.r_start_battery_on:
        value = device.r_start_battery
        volts = value / 100 if value and value > 100 else value
        conditions.append("по напряжению АКБ" + (f" {volts:.1f} В" if volts is not None else ""))
    if device.r_start_cron_on:
        conditions.append("по расписанию")
    return {"active": device.r_start_active, "conditions": conditions}


@router.get("/api/dashboard")
async def dashboard_data(context: dict = Depends(dashboard_context)):
    """Only display fields. Never serialize ORM objects or Telegram message IDs."""
    car = context["car"]
    snap = context["latest"]
    activity = context["activity"]
    device = context["device_settings"]
    return {
        **{key: context[key] for key in (
            "layout", "current_km", "current_mh", "fuel", "battery", "freshness",
            "service_plans", "fuel_totals", "obd_status", "start_status",
            "engine_source", "autostart_hours", "lights_until",
        )},
        "car_name": car.name if car else None,
        "device_id": car.starline_device_id if car else None,
        "latest": {key: snap[key] for key in (
            "id", "is_armed", "engine_on", "ctemperature", "etemperature", "outside_temp",
        )} if snap else None,
        "activity_at": activity[0].replace(tzinfo=timezone.utc) if activity else None,
        "collect_failed_at": (context["collect_error"] or {}).get("at"),
        "collection_failed": bool(context["collect_error"]),
        "start": start_conditions(device),
        "obd_checked": bool(device and device.obd_checked_at),
        "obd_errors": [{"code": e.code, "description": e.description} for e in context["obd_errors"]],
        "fuel_fills": [{
            "id": f.id, "detected_at": f.detected_at.replace(tzinfo=timezone.utc),
            "volume_litres": f.volume_litres, "price_per_litre": f.price_per_litre,
            "total_cost": f.total_cost, "status": f.status,
        } for f in context["fuel_fills"]],
    }


def daily_distances(car_id, since):
    """Прирост относится к моменту второго замера, включая переход через границу отчёта."""
    km = StarSnap.mileage_km
    points = select(StarSnap.id, StarSnap.ts, km.label("km")).where(
        StarSnap.car_id == car_id, km.isnot(None)
    ).cte()
    # Сначала исключаем провалы, затем пики. Иначе после нулевого выброса
    # последнее нормальное показание перед сбросом выглядит ложным пиком.
    for low in (True, False):
        p = points.c
        order = (p.ts, p.id)
        n = select(
            p.id, p.ts, p.km, func.lag(p.km).over(order_by=order).label("prev"),
            func.lead(p.km).over(order_by=order).label("next"),
        ).cte().c
        spike = and_(n.prev.isnot(None), n.next.isnot(None), n.prev <= n.next,
                     n.km < n.prev if low else n.km > n.next)
        points = select(n.id, n.ts, n.km).where(~spike).cte()
    p = points.c
    delta = p.km - func.lag(p.km).over(order_by=(p.ts, p.id))
    steps = select(p.ts, delta.label("delta")).cte("steps")
    # Устойчивое уменьшение счётчика начинает новую серию.
    d = steps.c.delta
    day = func.date(steps.c.ts)
    return select(day.label("day"), func.sum(case((d > 0, d), else_=0)).label("km")).where(
        steps.c.ts >= since
    ).group_by(day).subquery()


@router.get("/api/series")
async def series(
    days: int = Query(365, ge=1, le=36500, description="Глубина истории в днях"),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(get_current_user_from_cookie),
):
    """Дневные агрегаты снимков для графиков.

    Раньше дашборд встраивал 2000 последних снимков прямо в HTML: страница
    тяжелела, а история молча обрывалась на 2000-й записи (~83 дня при
    сборе раз в час). Здесь агрегация выполняется базой, поэтому глубина
    ограничена только сроком хранения данных.

    Границы суток — UTC (в SQLite `date(ts)` от строки без таймзоны),
    поэтому для UTC+6 «сегодня» может включать раннее утро.
    """
    car = await db.scalar(select(Car).where(Car.user_id == user.id).limit(1))
    if car is None:
        raise HTTPException(status_code=404, detail="Машина не найдена")

    since = naive_utcnow() - timedelta(days=days)
    distance = daily_distances(car.id, since)
    day = func.date(StarSnap.ts).label("d")
    rows = (await db.execute(
        select(
            day,
            func.max(distance.c.km).label("distance_km"),
            func.min(StarSnap.mileage_km).label("m_min"),
            func.max(StarSnap.mileage_km).label("m_max"),
            func.avg(StarSnap.fuel_litres).label("fuel_avg"),
            func.avg(StarSnap.speed_kmh).label("speed_avg"),
            func.count().label("n"),
        )
        .select_from(StarSnap).outerjoin(distance, distance.c.day == day)
        .where(StarSnap.car_id == car.id, StarSnap.ts >= since)
        .group_by(day)
        .order_by(day)
    )).all()

    points = [
        {
            "d": row.d,
            "distance_km": row.distance_km,
            "mileage_min": row.m_min,
            "mileage_max": row.m_max,
            "fuel_avg": round(row.fuel_avg, 2) if row.fuel_avg is not None else None,
            "speed_avg": round(row.speed_avg, 1) if row.speed_avg is not None else None,
            "n": row.n,
        }
        for row in rows
        if row.d
    ]

    return {
        "car_id": car.id,
        "days": days,
        "bucket": "day",
        "timezone": "UTC",
        "points": points,
        "total_points": len(points),
    }


@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, db: AsyncSession = Depends(get_db)):
    owner_exists = await db.scalar(select(User.id).limit(1)) is not None
    return HTMLResponse(render("auth/form.html", request=request, owner_exists=owner_exists))


@router.get("/register", response_class=HTMLResponse)
async def register_page(request: Request, db: AsyncSession = Depends(get_db)):
    # Регистрация закрыта после создания владельца: показывать форму,
    # которая гарантированно вернёт 403, — плохой сценарий.
    if await db.scalar(select(User.id).limit(1)) is not None:
        return RedirectResponse(url="/login", status_code=302)
    return HTMLResponse(render("auth/form.html", request=request, owner_exists=False))


@router.get("/setup", response_class=HTMLResponse)
async def setup_page(
    request: Request,
    user: User = Depends(get_current_user_from_cookie),
    layout: str = Depends(dashboard_layout),
):
    return HTMLResponse(render("setup.html", request=request, user=user, layout=layout))


@router.get("/starline-console", response_class=HTMLResponse)
async def starline_console_page(
    request: Request,
    user: User = Depends(get_current_user_from_cookie),
    db: AsyncSession = Depends(get_db),
):
    """Тестовая консоль StarLine API."""
    from app.models.car import Car
    result = await db.execute(
        select(Car).where(Car.user_id == user.id, Car.starline_device_id.isnot(None)).limit(1)
    )
    car = result.scalar_one_or_none()
    device_id = car.starline_device_id if car else "—"
    return HTMLResponse(render("starline_console.html", request=request, user=user, device_id=device_id))
