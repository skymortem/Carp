"""Заправки: обнаружение прироста топлива и цена литра из Telegram."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models.car import Car, FuelFill, StarSnap
from app.services import fuel, telegram


def _now_naive():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _snapshot(ts, litres):
    return {"ts": ts, "fuel_litres": litres}


@pytest.mark.asyncio
async def test_small_increase_is_not_a_fill(owner):
    from app.database import async_session

    async with async_session() as db:
        car = await db.get(Car, 1)
        db.add(StarSnap(car_id=1, ts=_now_naive() - timedelta(hours=1), fuel_litres=40.0))
        await db.commit()

        fill = await fuel.detect_fill(db, car, _snapshot(_now_naive(), 42.0))
        assert fill is None
        assert await db.scalar(select(FuelFill)) is None


@pytest.mark.asyncio
async def test_increase_creates_fill_with_volume(owner):
    from app.database import async_session

    async with async_session() as db:
        car = await db.get(Car, 1)
        db.add(StarSnap(car_id=1, ts=_now_naive() - timedelta(hours=1), fuel_litres=18.0))
        await db.commit()

        fill = await fuel.detect_fill(db, car, _snapshot(_now_naive(), 60.0))
        assert fill is not None
        assert fill.volume_litres == 42.0
        assert fill.status == "awaiting_price"
        assert fill.total_cost is None


@pytest.mark.asyncio
async def test_second_step_of_same_refuel_updates_volume(owner):
    from app.database import async_session

    async with async_session() as db:
        car = await db.get(Car, 1)
        db.add(StarSnap(car_id=1, ts=_now_naive() - timedelta(hours=2), fuel_litres=20.0))
        await db.commit()

        first = await fuel.detect_fill(db, car, _snapshot(_now_naive() - timedelta(hours=1), 45.0))
        db.add(StarSnap(car_id=1, ts=_now_naive() - timedelta(hours=1), fuel_litres=45.0))
        await db.commit()

        second = await fuel.detect_fill(db, car, _snapshot(_now_naive(), 60.0))
        assert second.id == first.id
        assert second.volume_litres == 40.0
        assert len((await db.execute(FuelFill.__table__.select())).all()) == 1


@pytest.mark.asyncio
async def test_price_answer_saves_cost(owner, monkeypatch):
    sent = []

    async def fake_send(text, chat_id=None):
        sent.append(text)
        return True

    monkeypatch.setattr(telegram, "send_message", fake_send)

    from app.database import async_session
    async with async_session() as db:
        db.add(FuelFill(car_id=1, detected_at=_now_naive(), prev_litres=20.0,
                        new_litres=62.0, volume_litres=42.0, status="awaiting_price"))
        await db.commit()

    reply = await fuel.handle_message("59,90 ₽", "1")
    assert "42.0 л" in reply and "2515.80" in reply

    async with async_session() as db:
        fill = await db.scalar(select(FuelFill))
        assert fill.status == "done"
        assert fill.price_per_litre == 59.9
        assert fill.total_cost == 2515.8


@pytest.mark.asyncio
async def test_unparsable_answer_asks_again(owner):
    from app.database import async_session
    async with async_session() as db:
        db.add(FuelFill(car_id=1, detected_at=_now_naive(), prev_litres=0.0,
                        new_litres=40.0, volume_litres=40.0, status="awaiting_price"))
        await db.commit()

    reply = await fuel.handle_message("дорого", "1")
    assert "число" in reply.lower()

    async with async_session() as db:
        assert (await db.scalar(select(FuelFill))).status == "awaiting_price"


@pytest.mark.asyncio
async def test_skip_closes_the_question(owner):
    from app.database import async_session
    async with async_session() as db:
        db.add(FuelFill(car_id=1, detected_at=_now_naive(), prev_litres=0.0,
                        new_litres=30.0, volume_litres=30.0, status="awaiting_price"))
        await db.commit()

    assert "без цены" in (await fuel.handle_message("/skip", "1"))
    async with async_session() as db:
        fill = await db.scalar(select(FuelFill))
        assert fill.status == "skipped"
        assert fill.price_per_litre is None


def test_parse_price_variants():
    assert fuel.parse_price("59.9") == 59.9
    assert fuel.parse_price("59,90 ₽") == 59.9
    assert fuel.parse_price("цена 61 рубль") == 61
    assert fuel.parse_price("дорого") is None
    assert fuel.parse_price("0") is None
    # Сумма чека — не цена литра, такое лучше переспросить.
    assert fuel.parse_price("2515") is None


@pytest.mark.parametrize("price", ["-59.90", "−59,90", "цена - 60", "− 50 ₽"])
def test_negative_prices(price):
    assert fuel.parse_price(price) is None


@pytest.mark.asyncio
async def test_reply_targets_question_and_deduplicates_updates(owner, monkeypatch):
    from app.config import settings
    from app.database import async_session
    from unittest.mock import AsyncMock

    monkeypatch.setattr(settings, "telegram_chat_id", "1")
    monkeypatch.setattr(settings, "telegram_bot_token", "test")
    monkeypatch.setattr(telegram, "HANDLER", fuel.handle_message)
    call = AsyncMock(side_effect=[{"message_id": i} for i in range(10, 30)])
    monkeypatch.setattr(telegram, "_call", call)
    async with async_session() as db:
        for i, volume in enumerate([25, 20]):
            fill = FuelFill(car_id=1, volume_litres=volume,
                            detected_at=_now_naive() - timedelta(days=2-i))
            db.add(fill)
            await db.commit()
            assert await fuel.ask_next_price(db, fill)

    async def reply(text, message_id, question=None):
        msg = {"text": text, "message_id": message_id, "chat": {"id": 1}}
        if question:
            msg["reply_to_message"] = {"message_id": question}
        await telegram._handle_update({"message": msg})

    await reply("40", 100)  # неоднозначный ответ
    await reply("62", 101, 11)
    await reply("62", 101, 11)
    await reply("63", 102, 11)  # уже закрытая заправка
    async with async_session() as db:
        a, b = (await db.scalars(select(FuelFill).order_by(FuelFill.id))).all()
        assert a.status == "awaiting_price"
        assert b.total_cost == 1240
    await reply("/skip", 103, 10)
    async with async_session() as db:
        assert (await db.get(FuelFill, 1)).status == "skipped"
    assert sum("Заправка обнаружена" in c.kwargs["text"] for c in call.call_args_list) == 2


@pytest.mark.asyncio
async def test_plain_reply_replay_does_not_consume_new_fill(owner, monkeypatch):
    from app.database import async_session
    from unittest.mock import AsyncMock
    monkeypatch.setattr(telegram, "send_message", AsyncMock(return_value=123))
    for i in range(2):
        async with async_session() as db:
            db.add(FuelFill(car_id=1, detected_at=_now_naive(), volume_litres=10))
            await db.commit()
        await fuel.handle_message("60", "1", message_id=100)
    async with async_session() as db:
        assert (await db.get(FuelFill, 2)).status == "awaiting_price"


@pytest.mark.asyncio
async def test_old_pending_question_without_message_id_is_reissued_once(owner, monkeypatch):
    from app.database import async_session
    from unittest.mock import AsyncMock

    send = AsyncMock(return_value=123)
    monkeypatch.setattr(telegram, "send_message", send)
    monkeypatch.setattr(telegram.settings, "telegram_chat_id", "1")
    async with async_session() as db:
        db.add(FuelFill(car_id=1, detected_at=_now_naive(), asked_at=_now_naive(), volume_litres=10))
        await db.commit()
        assert await fuel.ask_next_price(db)
        assert not await fuel.ask_next_price(db)
    send.assert_awaited_once()
    await fuel.handle_message("60", "1", message_id=124, reply_to_id=123)
    async with async_session() as db:
        assert (await db.get(FuelFill, 1)).total_cost == 600
