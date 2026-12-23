"""Моточасы из журнала событий StarLine.

Почему не `state.motohrs`: на части устройств (проверено на S96v2, CAN 4852)
это поле приходит `null` всегда — счётчик наработки не заполняется, и в базе
моточасы оставались пустыми. Журнал событий при этом отдаёт пары
«Двигатель запущен» / «Двигатель остановлен» с точностью до секунды, поэтому
наработку Carp считает сам и складывает интервалы работы двигателя.

Точка отсчёта (baseline):
  * первый снимок с пробегом в базе — «с момента, как машина появилась в Carp»,
    а не «последние 30 дней»;
  * при первой синхронизации запрашиваем не более 30 дней;
  * выбранная дата фиксируется в app_state и больше не сдвигается — иначе
    счётчик «уезжал» бы вперёд и старые моточасы пропадали.

Правила:
  * накопительные моточасы = сумма интервалов «двигатель работал» до момента T;
  * повторный разбор того же окна не создаёт дублей (ключ car_id + started_at);
  * незакрытая сессия считается до текущего момента — двигатель ещё работает;
  * если устройство всё-таки отдаёт `state.motohrs`, его значение главнее.
"""
import bisect
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable, Optional

from sqlalchemy import delete, func, select, tuple_

from app.models.car import AppState, EngineSession, StarSnap
from app.services.starline import StarLineError

logger = logging.getLogger(__name__)

# /json/v3/library/events. На S96v2 перед успешным автозапуском приходит 1040.
# 603 и 604 управляют дополнительным каналом, двигатель они не подтверждают.
START_ATTEMPTS = {1040, 1436, 1437, 1438, 1439}
START_TIMEOUT = 120  # не связывать потерянную попытку с позднейшим пуском
REMOTE_STARTS = {605, 613, 614, 615, 616, 617, 618, 619, 620}
ENGINE_ON = {601, 1037} | REMOTE_STARTS
ENGINE_OFF = {
    602,                               # общий «двигатель остановлен»
    1042,                              # остановлен
    606, 621, 622, 623, 624, 625,
    626, 627, 628,                     # остановки по способу инициирования
}

JOURNAL_DAYS = 30          # размер окна запроса журнала
OVERLAP_SECONDS = 6 * 3600  # перекрытие окон: события на стыке не теряются


def utc_naive(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value
    return value.astimezone(timezone.utc).replace(tzinfo=None)


def _ts_to_dt(ts: int) -> datetime:
    return datetime.fromtimestamp(int(ts), tz=timezone.utc).replace(tzinfo=None)


def _dt_to_ts(value: datetime) -> int:
    return int(value.replace(tzinfo=timezone.utc).timestamp())


@dataclass
class EngineRun:
    start: int
    start_event: int
    autostart_at: int | None = None
    end: int | None = None


def engine_runs(events: Iterable[dict]) -> list[EngineRun]:
    """Свернуть журнал в интервалы, сохранив способ и момент успешного пуска."""
    # При одинаковом времени попытка должна предшествовать подтверждению.
    ordered = sorted(
        ((int(item["timestamp"]), int(item["type"])) for item in events
         if isinstance(item, dict) and item.get("timestamp") and item.get("type") is not None),
        key=lambda pair: (pair[0], pair[1] not in START_ATTEMPTS, pair[1]),
    )
    runs = []
    current = None
    attempt = None
    for ts, code in ordered:
        if code in ENGINE_OFF:
            if current is not None:
                current.end = ts
            current = attempt = None
        elif code in (610, 1041, 1065):
            # Неудачная попытка или включение зажигания водителем.
            attempt = None
        elif code in START_ATTEMPTS and current is None:
            attempt = (ts, code)
        elif code in ENGINE_ON:
            if current is None:
                # S96v2: 1040, затем 1037. Ключ старой сессии и общий
                # счётчик привязаны к 1040. Прогрев считаем только с 1037.
                if attempt and ts - attempt[0] <= START_TIMEOUT:
                    current = EngineRun(*attempt, autostart_at=ts)
                else:
                    current = EngineRun(ts, code)
                runs.append(current)
                attempt = None
            # Некоторые блоки сообщают способ вторым событием того же пуска.
            if (code in REMOTE_STARTS and current.autostart_at is None
                    and ts - current.start <= START_TIMEOUT):
                current.start_event = code
                current.autostart_at = current.start
    return runs


def sessions_from_events(events: Iterable[dict]) -> list[tuple[int, Optional[int]]]:
    return [(run.start, run.end) for run in engine_runs(events)]


def parse_journal(events):
    try:
        runs = engine_runs(events)
        for run in runs:
            for ts in (run.start, run.autostart_at, run.end):
                if ts is not None:
                    _ts_to_dt(ts)
        return runs
    except (TypeError, ValueError, OverflowError, OSError) as exc:
        raise StarLineError("Некорректное событие двигателя") from exc


def matching_session(existing, run):
    # 1040 может прийти позже 1037. В этом случае в БД уже есть сессия
    # с ключом по подтверждению. Не дублируем её и не сдвигаем шкалу ТО.
    row = existing.get(_ts_to_dt(run.start))
    if row is None and run.autostart_at is not None:
        row = existing.get(_ts_to_dt(run.autostart_at))
    return row


def record_start(row, run):
    if run.autostart_at is not None:
        row.autostart_at = max(utc_naive(row.started_at), _ts_to_dt(run.autostart_at))
    elif row.autostart_at is not None:
        return  # Повторное неполное окно не отменяет подтверждённый пуск.
    row.start_event = run.start_event


async def backfill_starts(client, device_id, existing, since, now):
    """Сверить старые сессии без изменения границ и показаний для ТО."""
    missing = sorted(t for t, row in existing.items() if t < since and row.start_event is None)
    if not missing:
        return
    # До двух месячных окон за сбор. На стыке захватываем подтверждение пуска.
    start = _dt_to_ts(missing[0]) - START_TIMEOUT
    limit = min(_dt_to_ts(missing[-1]) + START_TIMEOUT, _dt_to_ts(now))
    for _ in range(2):
        end = min(start + JOURNAL_DAYS * 86400, limit)
        events = await client.get_events(device_id, start, end)
        for run in parse_journal(events):
            row = matching_session(existing, run)
            if row is not None and row.start_event is None:
                record_start(row, run)
        if end == limit:
            break
        start = end - START_TIMEOUT


async def autostart_minutes(db, car_id, until):
    """Сложить секунды до момента показания общего счётчика, округлить один раз."""
    rows = (await db.execute(
        select(EngineSession.start_event, EngineSession.autostart_at, EngineSession.ended_at)
        .where(EngineSession.car_id == car_id, EngineSession.started_at <= until)
    )).all()
    if not rows or any(code is None for code, _, _ in rows):
        return None
    limit = utc_naive(until)
    seconds = 0
    for _, start, end in rows:
        if start is not None:
            stop = min(limit, utc_naive(end)) if end else limit
            seconds += max(0, (stop - utc_naive(start)).total_seconds())
    return round(seconds / 60)


class Cumulative:
    """Ответ «сколько наработано на момент T» по списку сессий.

    Префиксные суммы считаются один раз, дальше каждый снимок — бинарный
    поиск: иначе пересчёт истории был бы O(снимки × сессии).
    """

    def __init__(self, sessions: Iterable[EngineSession], now: Optional[datetime] = None):
        self._now = utc_naive(now or datetime.now(timezone.utc))
        self._starts: list[datetime] = []
        self._ends: list[datetime] = []
        self._prefix: list[float] = []

        total = 0.0
        for row in sorted(sessions, key=lambda item: utc_naive(item.started_at)):
            started = utc_naive(row.started_at)
            ended = utc_naive(row.ended_at) if row.ended_at is not None else self._now
            if ended <= started:
                continue
            total += (ended - started).total_seconds() / 60
            self._starts.append(started)
            self._ends.append(ended)
            self._prefix.append(total)

    @property
    def first(self) -> Optional[datetime]:
        return self._starts[0] if self._starts else None

    def at(self, moment: Optional[datetime] = None) -> float:
        """Наработка в минутах на момент `moment` (по умолчанию — сейчас)."""
        limit = utc_naive(moment) if moment is not None else self._now
        index = bisect.bisect_right(self._starts, limit) - 1
        if index < 0:
            return 0.0
        before = self._prefix[index - 1] if index else 0.0
        started, ended = self._starts[index], self._ends[index]
        return before + max(0.0, (min(ended, limit) - started).total_seconds() / 60)


def _baseline_key(car_id: int) -> str:
    return f"engine_baseline_{car_id}"


async def baseline(db, car, now: Optional[datetime] = None, first_ts=None) -> datetime:
    """Дата, с которой считаются моточасы. Выбирается один раз и не сдвигается."""
    now = utc_naive(now or datetime.now(timezone.utc))
    raw = await db.scalar(select(AppState.value).where(AppState.key == _baseline_key(car.id)))
    if raw:
        try:
            return utc_naive(datetime.fromisoformat(raw))
        except ValueError:
            logger.warning("Не читается сохранённая точка отсчёта моточасов: %r", raw)

    floor = now - timedelta(days=JOURNAL_DAYS)
    first_record = await db.scalar(
        select(func.min(StarSnap.ts)).where(
            StarSnap.car_id == car.id, StarSnap.mileage_km.isnot(None)
        )
    )
    if first_ts is not None and (first_record is None or utc_naive(first_ts) < utc_naive(first_record)):
        first_record = first_ts
    moment = max(utc_naive(first_record), floor) if first_record else floor
    moment = moment.replace(microsecond=0)
    await db.merge(AppState(key=_baseline_key(car.id), value=moment.isoformat()))
    logger.info("Моточасы: точка отсчёта для car=%s — %s", car.id, moment)
    return moment


async def sync_sessions(db, client, car, now: Optional[datetime] = None, *, first_ts=None) -> tuple[int, int]:
    """Дотянуть сессии работы двигателя из журнала StarLine.

    Возвращает (новых/уточнённых, удалённых). Удаляются сессии раньше точки
    отсчёта — это разовая чистка данных, накопленных прежней версией, которая
    считала от «последних 30 дней» независимо от истории Carp.
    """
    if not car.starline_device_id:
        return 0, 0

    now = utc_naive(now or datetime.now(timezone.utc))

    last_start = await db.scalar(
        select(EngineSession.started_at)
        .where(EngineSession.car_id == car.id)
        .order_by(EngineSession.started_at.desc())
        .limit(1)
    )
    start_point = await baseline(db, car, now, first_ts)
    if last_start is None:
        since = start_point
    else:
        since = max(utc_naive(last_start) - timedelta(seconds=OVERLAP_SECONDS), start_point)

    events = await client.get_events(car.starline_device_id, _dt_to_ts(since), _dt_to_ts(now))
    parsed = parse_journal(events)
    start_ts = _dt_to_ts(start_point)

    existing = {
        utc_naive(row.started_at): row
        for row in (await db.execute(
            select(EngineSession).where(EngineSession.car_id == car.id)
        )).scalars().all()
    }

    # Если начало окна отрезало попытку, 1037 всё ещё относится к тому же пуску.
    confirmed = {utc_naive(row.autostart_at): row for row in existing.values() if row.autostart_at}
    dirty = []
    for run in parsed:
        start, end = run.start, run.end
        if end is not None and end <= start_ts:
            continue  # сессия целиком до точки отсчёта
        # «Запущен» мог случиться до точки отсчёта, а «остановлен» — после:
        # обрезаем начало, иначе сессия захватит время вне истории Carp.
        started_at = _ts_to_dt(max(start, start_ts))
        ended_at = _ts_to_dt(end) if end is not None else None
        row = matching_session(existing, run) or confirmed.get(started_at)
        if row is None and start < start_ts:
            row = existing.get(started_at)
        if row is None:
            row = EngineSession(car_id=car.id, started_at=started_at, ended_at=ended_at)
            db.add(row)
            existing[started_at] = row
            dirty.append(started_at)
        elif ended_at is not None and (row.ended_at is None or utc_naive(row.ended_at) < ended_at):
            # Сессия была открытой (или закрылась раньше) — журнал уточнил конец.
            row.ended_at = ended_at
            dirty.append(utc_naive(row.started_at))
        record_start(row, run)

    try:
        await backfill_starts(client, car.starline_device_id, existing, since, now)
    except StarLineError as exc:
        logger.info("Не удалось уточнить старые запуски: %s", exc)

    removed = await db.execute(
        delete(EngineSession).where(
            EngineSession.car_id == car.id,
            EngineSession.started_at < start_point,
        )
    )
    removed_count = removed.rowcount or 0
    if dirty or removed_count:
        await recompute_snapshots(db, car.id, since=None if removed_count else min(dirty))
    return len(dirty), removed_count


def total_minutes(sessions: Iterable[EngineSession], until: Optional[datetime] = None,
                  now: Optional[datetime] = None) -> float:
    """Сумма работы двигателя в минутах на момент `until` (по умолчанию — сейчас)."""
    return Cumulative(sessions, now).at(until)


async def cumulative_minutes(db, car_id: int, until: Optional[datetime] = None) -> Optional[int]:
    """Накопительные моточасы (минуты) или None, если сессий ещё нет."""
    rows = (await db.execute(
        select(EngineSession).where(EngineSession.car_id == car_id)
    )).scalars().all()
    if not rows:
        return None
    return int(round(Cumulative(rows).at(until)))


async def native_reference(db, car_id, ts) -> Optional[StarSnap]:
    """Шкала ТО задаётся предыдущим счётчиком или, до его появления, журналом."""
    earlier = select(StarSnap).where(
        StarSnap.car_id == car_id, StarSnap.ts <= ts, StarSnap.motohours_minutes.isnot(None)
    ).order_by(StarSnap.ts.desc(), StarSnap.id.desc()).limit(1)
    native = await db.scalar(earlier.where(StarSnap.motohours_native.isnot(None)))
    return native or await db.scalar(earlier)


async def align_native(db, snap, reference):
    """Сохранить исходный счётчик и продолжить существующую шкалу для ТО."""
    if reference is None or reference.motohours_source == "unknown":
        return
    if reference.motohours_native is not None:
        offset = reference.motohours_minutes - reference.motohours_native
        snap.motohours_minutes = snap.motohours_native + offset
    elif reference.motohours_source == "events":
        # Первый родной счётчик после расчётной истории. Добавляем к прежнему
        # показанию только работу двигателя между двумя замерами.
        minutes = await cumulative_minutes(db, snap.car_id, snap.ts)
        snap.motohours_calculated = minutes
        increment = (minutes or 0) - (reference.motohours_calculated or 0)
        snap.motohours_minutes = reference.motohours_minutes + max(0, increment)


async def recompute_snapshots(db, car_id: int, *, since=None, batch_size: int = 1000) -> int:
    """Обновить изменённый участок истории. Транзакцией управляет вызывающий код."""
    rows = (await db.scalars(select(EngineSession).where(EngineSession.car_id == car_id))).all()
    series = Cumulative(rows)
    query = select(StarSnap).where(StarSnap.car_id == car_id)
    offset = 0
    if since is not None:
        since = utc_naive(since)
        anchor = await db.scalar(query.where(
            StarSnap.ts < since, StarSnap.motohours_source.in_(("native", "unknown")),
            StarSnap.motohours_minutes.isnot(None)
        ).order_by(StarSnap.ts.desc(), StarSnap.id.desc()).limit(1))
        if anchor:
            offset = anchor.motohours_minutes - round(series.at(anchor.ts))
        query = query.where(StarSnap.ts >= since)

    updated = 0
    cursor = None
    while True:
        page = query.order_by(StarSnap.ts, StarSnap.id).limit(batch_size)
        if cursor:
            page = page.where(tuple_(StarSnap.ts, StarSnap.id) > cursor)
        snaps = (await db.scalars(page)).all()
        if not snaps:
            break
        for snap in snaps:
            ts = utc_naive(snap.ts)
            minutes = round(series.at(ts)) if series.first and ts >= series.first else None
            if snap.motohours_native is not None:
                # При первом появлении счётчика после журнала шкала уже согласована
                # в save_snapshot. Поздние события не меняют точки привязки ТО.
                value = snap.motohours_minutes if snap.motohours_minutes is not None else snap.motohours_native
                source = "native"
            elif snap.motohours_source == "unknown" and snap.motohours_minutes is not None:
                value, source = snap.motohours_minutes, "unknown"
            elif minutes is not None:
                value, source = minutes + offset, "events"
            else:
                value, source = None, None
            if source in ("native", "unknown"):
                # К показанию устройства прибавляем только работу ПОСЛЕ замера.
                offset = value - (minutes or 0)
            if (snap.motohours_minutes, snap.motohours_source, snap.motohours_calculated) != (value, source, minutes):
                snap.motohours_minutes = value
                snap.motohours_source = source
                snap.motohours_calculated = minutes
                updated += 1
        await db.flush()
        cursor = (snaps[-1].ts, snaps[-1].id)
        if len(snaps) < batch_size:
            break
    return updated
