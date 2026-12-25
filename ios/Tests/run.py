"""Run the Swift client against an isolated Carp server, without access to real integrations."""
import asyncio
import os
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import uvicorn

IOS = Path(__file__).resolve().parents[1]


async def run():
    from app.main import app
    from app.database import init_db, engine
    from app.routers import starline
    from app.services import weather, telegram
    from httpx import AsyncHTTPTransport

    await init_db()
    now = int(time.time())
    fake = AsyncMock()
    fake.get_user_devices.return_value = [{"device_id": "test1", "name": "Volkswagen Tiguan R"}]
    fake.get_device_data.side_effect = [
        {"obd": {"ts": now - 86400, "mileage": 84275, "fuel_litres": 10}, "state": {"arm": 0}},
        {"obd": {"ts": now - 420, "mileage": 84320, "fuel_litres": 38},
         "activity_ts": now - 60, "state": {"arm": 1, "ign": 0, "motohrs": 84528},
         "common": {"ctemp": 19, "etemp": 62, "battery": 12.6},
         "r_start": {"temp": {"has": True, "value": -15}}},
    ]
    fake.get_events.return_value = [
        {"type": 605, "timestamp": now - 1800}, {"type": 602, "timestamp": now - 900},
    ]
    fake.get_obd_errors.return_value = []
    fake.api_request.return_value = Mock(json=lambda: {"ok": True})
    starline.configured_client = lambda: fake
    starline.cached_client = lambda *args: fake
    starline.persist_settings = lambda _: None
    telegram.restart = AsyncMock()
    telegram.send_message = AsyncMock(return_value=False)
    weather.current_temperature = AsyncMock(return_value=-2)
    AsyncHTTPTransport.handle_async_request = AsyncMock(side_effect=AssertionError("External transport"))

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, lifespan="off", log_level="warning"))
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            while not server.started:
                if task.done():
                    await task
                    raise RuntimeError("Server did not start")
                await asyncio.sleep(0.02)
            client = await asyncio.create_subprocess_exec("./client", f"http://127.0.0.1:{port}")
            if await asyncio.wait_for(client.wait(), timeout=45):
                raise RuntimeError("Swift checks failed")
            AsyncHTTPTransport.handle_async_request.assert_not_called()
        finally:
            server.should_exit = True
            await task
            await engine.dispose()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="carp-ios-") as work:
        os.chdir(work)
        sys.path.insert(0, str(IOS.parent / "backend"))
        os.environ.update(SECRET_KEY="local-ios-test-only-secret-at-least-32-bytes",
                          DATABASE_URL="sqlite+aiosqlite:///test.db", TELEGRAM_BOT_TOKEN="",
                          TELEGRAM_CHAT_ID="", STARLINE_APP_ID="", STARLINE_APP_SECRET="",
                          STARLINE_LOGIN="", STARLINE_PASSWORD="", FUEL_FILL_MIN_LITRES="5")
        subprocess.run(["swiftc", *sorted((IOS / "Carp/Core").glob("*.swift")),
                        IOS / "Tests/Integration.swift", "-o", "client"], check=True)
        asyncio.run(run())
