"""Сбор данных: один цикл для кнопки и планировщика.

Отсюда же накапливаются две вещи, которых нет в самом StarLine:
история ошибок OBD (API отдаёт только текущий список) и последние
настройки устройства (автозапуск).
"""
import asyncio
import logging
from collections import defaultdict
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import func, select, update

from app.models.car import Car, DeviceSettings, ObdError, StarSnap
from app.services import enginetime, fuel, weather
from app.services.starline import StarLineClient, StarLineError

logger = logging.getLogger(__name__)

collection_locks = defaultdict(asyncio.Lock)

# Поля, которые не участвуют в проверке «такой снимок уже был»: погода
# приходит из другого источника и меняется сама по себе, моточасы —
# расчётная величина, которая растёт от часа к часу.
DEDUPE_IGNORED = {"outside_temp", "motohours_minutes"}


def utcnow_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _as_naive_utc(value) -> Optional[datetime]:
    if isinstance(value, bool):
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None) if value.tzinfo is None else value.astimezone(timezone.utc).replace(tzinfo=None)
    try:
        timestamp = int(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if timestamp <= 0:
        return None
    try:
        return datetime.fromtimestamp(timestamp, tz=timezone.utc).replace(tzinfo=None)
    except (ValueError, OverflowError, OSError):
        return None


async def collect_full(client, device_id: str) -> tuple[dict, dict]:
    """Снять показания и диагностику за один цикл.

    Возвращает (snapshot, extras), где extras:
      activity_ts — время последней активности устройства по данным StarLine,
      r_start — настройки автозапуска (dict),
      errors  — текущие ошибки OBD (list) либо None, если запрос не удался
                (тогда историю не трогаем, чтобы не закрыть активные коды).
    """
    device_data = await client.get_device_data(device_id)
    snapshot = StarLineClient.parse_snapshot(device_data)
    # An events window is NOT an accumulated engine-hours counter.

    snapshot["outside_temp"] = await weather.current_temperature(
        snapshot.get("lat"), snapshot.get("lon")
    )

    extras = {"r_start": StarLineClient.parse_r_start(device_data), "errors": None,
              "activity_ts": device_data.get("activity_ts")}
    try:
        extras["errors"] = await client.get_obd_errors(device_id)
    except StarLineError as exc:
        logger.info("Ошибки OBD недоступны: %s", exc)

    return snapshot, extras


async def collect_snapshot(client, device_id):
    snapshot, _ = await collect_full(client, device_id)
    return snapshot


async def save_snapshot(db, car_id, snapshot, *, reference=None, activity_ts=None):
    # Устройство может выходить на связь с прежним снимком OBD. Не плодим
    # снимки и не откатываем время активности при запоздавшем ответе.
    activity = _as_naive_utc(activity_ts)
    if activity is not None and activity <= utcnow_naive():
        await db.execute(update(Car).where(
            Car.id == car_id,
            Car.last_activity_at.is_(None) | (Car.last_activity_at < activity),
        ).values(last_activity_at=activity))

    comparable = {k: v for k, v in snapshot.items() if k not in DEDUPE_IGNORED}
    native = snapshot.get("motohours_minutes")
    # При неизменном времени OBD охрану могут снять и снова включить.
    # Сравнение со всеми снимками потеряло бы последний переход.
    last_id = select(func.max(StarSnap.id)).where(
        StarSnap.car_id == car_id, StarSnap.ts == snapshot["ts"]
    ).scalar_subquery()
    query = select(StarSnap).where(
        StarSnap.id == last_id,
        *(getattr(StarSnap, key) == value for key, value in comparable.items())
    )
    if native is not None:
        query = query.where(StarSnap.motohours_native == native)
    existing = await db.scalar(query)
    if existing is not None:
        return existing
    snap = StarSnap(car_id=car_id, **snapshot, motohours_native=native,
                    motohours_source="native" if native is not None else None)
    if native is not None:
        reference = reference or await enginetime.native_reference(db, car_id, snap.ts)
        await enginetime.align_native(db, snap, reference)
    db.add(snap)
    await db.flush()
    await db.refresh(snap)
    return snap


async def sync_obd_errors(db, car_id: int, items: list[dict]) -> None:
    """Свести текущий список ошибок с историей.

    Новые коды добавляются, встреченные обновляются, пропавшие закрываются
    (is_active=False), а не удаляются — история остаётся для дашборда и ТО.
    """
    now = utcnow_naive()
    rows = (await db.execute(
        select(ObdError).where(ObdError.car_id == car_id, ObdError.is_active.is_(True))
    )).scalars().all()
    active = {row.code: row for row in rows}
    seen: set[str] = set()

    for item in items:
        code = str(item.get("error") or "").strip()
        if not code or code in seen:
            continue
        seen.add(code)
        description = _describe(item.get("descriptions"))
        warning = _integer(item.get("warning_level"))

        row = active.get(code)
        if row is not None:
            row.last_seen = now
            if description:
                row.description = description
            if warning is not None:
                row.warning_level = warning
            continue

        db.add(ObdError(
            car_id=car_id,
            code=code,
            description=description,
            warning_level=warning,
            first_seen=_as_naive_utc(item.get("error_ts")) or now,
            last_seen=now,
            is_active=True,
        ))

    for code, row in active.items():
        if code not in seen:
            row.is_active = False
            row.resolved_at = now


async def save_diagnostics(db, car_id: int, extras: dict) -> None:
    row = await db.scalar(select(DeviceSettings).where(DeviceSettings.car_id == car_id))
    if row is None:
        row = DeviceSettings(car_id=car_id)
        db.add(row)
    now = utcnow_naive()
    row.fetched_at = row.obd_checked_at = row.start_checked_at = now
    if extras["errors"] is not None:
        await sync_obd_errors(db, car_id, extras["errors"])
        row.obd_success_at = now
    values = extras["r_start"]
    if any(v is not None for k, v in values.items() if k.endswith("_on")):
        row.start_success_at = now
        for key, value in values.items():
            setattr(row, key, value)


async def collect_and_store(client, db, car) -> tuple[dict, dict]:
    """Ручной и плановый сбор одной машины выполняются последовательно."""
    async with collection_locks[car.id]:
        try:
            snapshot, extras = await collect_full(client, car.starline_device_id)
            previous_ts = await db.scalar(
                select(func.max(StarSnap.ts)).where(StarSnap.car_id == car.id)
            )
            events_ok = False
            reference = None
            native = snapshot["motohours_minutes"]
            if native is not None:
                reference = await enginetime.native_reference(db, car.id, snapshot["ts"])
            if native is None or (reference and reference.motohours_source == "events"):
                try:
                    first_ts = snapshot["ts"] if snapshot.get("mileage_km") is not None else None
                    await enginetime.sync_sessions(db, client, car, first_ts=first_ts)
                    events_ok = True
                except StarLineError as exc:
                    logger.info("Журнал событий недоступен: %s", exc)

            snap = await save_snapshot(
                db, car.id, snapshot, reference=reference, activity_ts=extras.get("activity_ts")
            )
            if events_ok and native is None:
                await enginetime.recompute_snapshots(db, car.id, since=snap.ts)
            snapshot["motohours_minutes"] = snap.motohours_minutes
            fill = None
            if previous_ts is None or snap.ts > previous_ts:
                fill = await fuel.detect_fill(db, car, snapshot)
            await save_diagnostics(db, car.id, extras)
            await db.commit()
        except (Exception, asyncio.CancelledError):
            await db.rollback()
            raise

        # Сама запись awaiting_price служит очередью. При сбое доставки
        # следующий сбор повторит вопрос даже при неизменившемся снимке.
        await fuel.ask_next_price(db)
        return snapshot, {"snap": snap, "fuel_fill": fill, **extras}


def _describe(raw) -> Optional[str]:
    if isinstance(raw, (list, tuple)):
        parts = [str(item).strip() for item in raw if str(item).strip()]
        return "; ".join(parts)[:500] or None
    if isinstance(raw, str):
        return raw.strip()[:500] or None
    return None


def _integer(raw) -> Optional[int]:
    if raw is None or isinstance(raw, bool):
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None
