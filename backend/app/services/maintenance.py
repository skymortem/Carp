"""Единый расчет сроков ТО. Накопительные моточасы выражены в минутах."""
import calendar
import math
from datetime import datetime, timezone

from sqlalchemy import select
from app.models.car import StarSnap


async def current_readings(db, car_id, *, before=None):
    values = []
    for column in (StarSnap.mileage_km, StarSnap.motohours_minutes):
        query = select(column).where(StarSnap.car_id == car_id, column.isnot(None))
        if before is not None:
            query = query.where(StarSnap.ts < before)
        value = await db.scalar(query.order_by(StarSnap.ts.desc(), StarSnap.id.desc()).limit(1))
        values.append(value)
    return tuple(values)


def format_hours(minutes):
    return '—' if minutes is None else f'{minutes // 60} ч {minutes % 60} мин'


def plan_status(plan, km, minutes, now=None):
    now = now or datetime.now(timezone.utc)
    labels = []
    limits = []
    progress = []
    check_counter = False
    active = plan.last_date is not None

    def limit(left, threshold, label):
        # Километры, часы и дни сравниваем в долях порога предупреждения.
        # 0 — пора обслуживать, 1 — начало зоны «скоро».
        limits.append((left / threshold, label))
        labels.append(label)

    def counter(interval, baseline, current, threshold, unit, reason, scale=1):
        nonlocal check_counter
        if interval is None:
            return
        fraction = None
        if baseline is None:
            labels.append(f'{unit}: нет точки отсчета')
        elif current is None:
            labels.append(f'{unit}: нет показаний')
        elif current < baseline:
            labels.append(f'{unit}: показание ниже значения при ТО — проверьте счетчик')
            check_counter = True
        else:
            left = baseline + interval * scale - current
            fraction = min(1.0, (current - baseline) / (interval * scale)) if interval > 0 else None
            label = f'ТО требуется {reason}' if left <= 0 else f'{math.ceil(left / scale)} {unit}'
            limit(left, threshold, label)
        progress.append(dict(title='Пробег' if scale == 1 else 'Моточасы',
                             interval=f'{interval} {unit}', fraction=fraction, label=labels[-1]))

    counter(plan.interval_km, plan.last_mileage_km, km, 1000, 'км', 'по пробегу')
    counter(plan.interval_motohours, plan.last_motohours, minutes, 50 * 60, 'ч', 'по моточасам', 60)
    if plan.interval_months is not None:
        fraction = None
        if plan.last_date is None:
            labels.append('дата: нет точки отсчета')
        else:
            last = plan.last_date.replace(tzinfo=timezone.utc)
            month_index = last.year * 12 + last.month - 1 + plan.interval_months
            year, month = divmod(month_index, 12)
            month += 1
            deadline = last.replace(year=year, month=month,
                day=min(last.day, calendar.monthrange(year, month)[1]))
            seconds = (deadline - now).total_seconds()
            label = 'ТО требуется по дате' if seconds <= 0 else f'{math.ceil(seconds / 86400)} дн'
            limit(seconds, 30 * 86400, label)
            span = (deadline - last).total_seconds()
            if span > 0:
                fraction = max(0, min(1, 1 - seconds / span))
        progress.append(dict(title='Срок', interval=f'{plan.interval_months} мес.',
                             fraction=fraction, label=labels[-1]))
    status = ', '.join(labels) or '—'
    remaining, nearest = min(limits, key=lambda item: item[0], default=(None, None))
    overdue = remaining is not None and remaining <= 0
    soon = remaining is not None and 0 < remaining <= 1
    return dict(status=status, remain=status, urgent=check_counter or soon or overdue,
                overdue=overdue, soon=soon, active=active,
                check_counter=check_counter, remaining_ratio=remaining, nearest=nearest, progress=progress)


def upcoming_services(plans, km, minutes, now=None):
    now = now or datetime.now(timezone.utc)
    items = [{"name": p.name, **plan_status(p, km, minutes, now)} for p in plans]
    return sorted(items, key=lambda p: (
        p["remaining_ratio"] if p["remaining_ratio"] is not None else math.inf, p["name"]
    ))
