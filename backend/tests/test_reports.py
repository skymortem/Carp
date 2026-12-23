"""Страница «Отчёты»: пробег по месяцам, расходы на топливо и цена литра."""
from datetime import datetime, timedelta

import pytest

from app.models.car import FuelFill


REPORT_NOW = datetime(2026, 3, 15, 12)


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    monkeypatch.setattr("app.routers.reports.naive_utcnow", lambda: REPORT_NOW)


def _fill(days_ago: float, volume: float, price: float | None, status: str = "done"):
    return FuelFill(
        car_id=1,
        detected_at=REPORT_NOW - timedelta(days=days_ago),
        prev_litres=10.0,
        new_litres=10.0 + volume,
        volume_litres=volume,
        price_per_litre=price,
        total_cost=round(price * volume, 2) if price is not None else None,
        status=status,
    )


@pytest.mark.asyncio
async def test_reports_page_requires_login(client):
    response = await client.get("/reports", follow_redirects=False)
    assert response.status_code in (302, 303, 401)


@pytest.mark.asyncio
async def test_reports_page_shows_three_sections(owner):
    response = await owner.get("/reports")
    assert response.status_code == 200
    page = response.text
    for heading in ("Пробег по месяцам", "Расходы на топливо по месяцам", "Цена топлива"):
        assert heading in page
    assert "mileageChart" in page and "fuelCostChart" in page and "priceChart" in page


@pytest.mark.asyncio
async def test_dashboard_no_longer_has_charts_or_last_records(owner):
    page = (await owner.get("/dashboard")).text
    assert "Пробег по месяцам" not in page
    assert "Последние записи" not in page
    assert "/reports" in page  # ссылка на отчёты вместо графиков


@pytest.mark.asyncio
async def test_fuel_report_sums_costs_per_month(owner):
    from app.database import async_session

    today = REPORT_NOW
    async with async_session() as db:
        db.add(_fill(1, 40.0, 60.0))    # текущий месяц: 2400
        db.add(_fill(2, 30.0, 62.0))    # текущий месяц: 1860
        db.add(_fill(35, 50.0, 55.0))   # прошлый месяц: 2750
        db.add(_fill(3, 20.0, None, status="awaiting_price"))  # без цены — не в счёт
        await db.commit()

    payload = (await owner.get("/api/reports/fuel?days=365")).json()
    by_month = {item["m"]: item for item in payload["months"]}
    current = today.strftime("%Y-%m")
    previous = (today.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")

    assert by_month[current]["cost"] == 4260.0
    assert by_month[current]["litres"] == 70.0
    assert by_month[current]["fills"] == 2
    assert by_month[previous]["cost"] == 2750.0
    assert payload["totals"]["cost"] == 7010.0

    # Цена литра — по каждой заправке, без записей без цены.
    assert [item["price"] for item in payload["prices"]] == [55.0, 62.0, 60.0]


@pytest.mark.asyncio
async def test_fuel_report_is_empty_without_fills(owner):
    payload = (await owner.get("/api/reports/fuel")).json()
    assert payload["months"] == []
    assert payload["prices"] == []
    assert payload["totals"] == {"cost": 0.0, "litres": 0.0}


@pytest.mark.asyncio
async def test_fuel_report_respects_window(owner):
    from app.database import async_session

    async with async_session() as db:
        db.add(_fill(400, 40.0, 50.0))  # старше года
        db.add(_fill(1, 10.0, 50.0))
        await db.commit()

    payload = (await owner.get("/api/reports/fuel?days=365")).json()
    assert sum(item["cost"] for item in payload["months"]) == 500.0
    assert len(payload["prices"]) == 1


@pytest.mark.asyncio
async def test_mileage_chart_uses_distance_not_daily_extrema(owner):
    import re
    import shutil
    import subprocess
    if not shutil.which("node"):
        pytest.skip("Node.js required")
    page = (await owner.get("/reports")).text
    script = next(s for s in re.findall(r"<script>(.*?)</script>", page, re.S) if "mileageByMonth" in s)
    subprocess.run(["node", "-e", "const document = {addEventListener(){}};\n" + script + """
        const months = mileageByMonth([
            {d:'2026-01-31', mileage_min:10000, mileage_max:10000, distance_km:0},
            {d:'2026-02-01', mileage_min:10045, mileage_max:10045, distance_km:45},
            {d:'2026-02-02', mileage_min:10055, mileage_max:10055, distance_km:10}
        ]);
        if (months['2026-01'] !== 0 || months['2026-02'] !== 55) throw Error('distance');
    """], check=True)
