from datetime import timedelta
from typing import Optional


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

    if not 0 <= value <= 100:
        return None
    if str(raw_type or "").lower() == "percent" or value > 20:
        return {"value": int(round(value)), "unit": "%", "low": value < 30, "kind": "percent"}
    return {"value": round(value, 1), "unit": "В", "low": value < 11.8, "kind": "volt"}


def estimate_range(rows):
    """Грубая оценка по непрерывным отрезкам между повышениями уровня."""
    if not rows or rows[-1].fuel_litres is None or not 0 <= rows[-1].fuel_litres < float("inf"):
        return None

    distance = consumed = 0

    def add_segment(first, last):
        nonlocal distance, consumed
        if first is None:
            return
        km = last.mileage_km - first.mileage_km
        litres = first.fuel_litres - last.fuel_litres
        # Исключаем короткие отрезки с шумом датчика и скачки одометра.
        if km >= 50 and litres >= 3 and 2 <= 100 * litres / km <= 40:
            distance += km
            consumed += litres

    first = previous = None
    for row in rows:
        valid = (row.mileage_km is not None and row.fuel_litres is not None
                 and 0 <= row.fuel_litres < float("inf"))
        if not valid or (previous and (
            row.mileage_km < previous.mileage_km or row.fuel_litres > previous.fuel_litres
            or row.ts - previous.ts > timedelta(days=2)
        )):
            add_segment(first, previous)
            first = previous = None
        if valid:
            first = first or row
            previous = row
    add_segment(first, previous)
    if distance >= 100 and consumed >= 5:
        return dict(km=round(rows[-1].fuel_litres * distance / consumed),
                    per_hundred=round(100 * consumed / distance, 1), distance=distance)
    return None
