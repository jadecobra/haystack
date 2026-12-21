from __future__ import annotations

import asyncio
import os
import threading
import time
import unittest
from collections.abc import Callable
from typing import Any
from unittest import mock

import httpx

from app.main import app
from app.metrics import LOCKED_LABELS, TREASURY_LABEL


def _fake_analyze_payload() -> dict[str, Any]:
    years = ["2024", "2023", "2022", "2021", "2020"]
    return {
        "ticker": "AAPL",
        "years": years,
        "rows": [
            {
                "metric": label,
                "values": {y: ("1.0%" if i < 14 else "$1.00") for y in years},
                "raw": {y: (0.01 if i < 14 else 1.0) for y in years},
            }
            for i, label in enumerate(LOCKED_LABELS)
        ],
        "source": "edgar",
        "status": "success",
        "message": "mocked",
        "treasury_label": TREASURY_LABEL,
    }


async def _probe_health_while_route_blocks(
    method: str,
    path: str,
    patch_target: str,
    result_factory: Callable[[], Any],
    headers: dict[str, str] | None = None,
) -> tuple[bool, httpx.Response, float, bool, httpx.Response]:
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    def slow_call(*_args: Any, **_kwargs: Any) -> Any:
        started.set()
        release.wait(timeout=2.0)
        finished.set()
        return result_factory()

    with mock.patch(patch_target, side_effect=slow_call):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            t0 = time.perf_counter()
            slow_task = asyncio.create_task(client.request(method, path, headers=headers))
            try:
                while not started.is_set() and not slow_task.done():
                    await asyncio.sleep(0.01)
                health_resp = await client.get("/health")
                elapsed = time.perf_counter() - t0
                still_running = (not finished.is_set()) and (not slow_task.done())
                release.set()
                slow_resp = await slow_task
            finally:
                release.set()

    return started.is_set(), health_resp, elapsed, still_running, slow_resp


class TestEventLoopNonBlocking(unittest.TestCase):
    def test_health_responds_while_analyze_is_running(self) -> None:
        started, health_resp, elapsed, still_running, slow_resp = asyncio.run(
            _probe_health_while_route_blocks(
                "GET",
                "/analyze/AAPL",
                "app.main.analyze",
                _fake_analyze_payload,
            )
        )
        self.assertTrue(started)
        self.assertEqual(health_resp.status_code, 200)
        self.assertLess(elapsed, 1.0)
        self.assertTrue(still_running)
        self.assertEqual(slow_resp.status_code, 200)

    def test_health_responds_while_screen_snapshot_is_running(self) -> None:
        started, health_resp, elapsed, still_running, slow_resp = asyncio.run(
            _probe_health_while_route_blocks(
                "GET",
                "/screen/sp500-oe-yield",
                "app.main.load_snapshot",
                lambda: {"universe": "sp500", "rows": []},
            )
        )
        self.assertTrue(started)
        self.assertEqual(health_resp.status_code, 200)
        self.assertLess(elapsed, 1.0)
        self.assertTrue(still_running)
        self.assertEqual(slow_resp.status_code, 200)

    def test_health_responds_while_screen_rebuild_is_running(self) -> None:
        with mock.patch.dict(os.environ, {"SCREEN_REBUILD_TOKEN": "test-token"}, clear=False):
            started, health_resp, elapsed, still_running, slow_resp = asyncio.run(
                _probe_health_while_route_blocks(
                    "POST",
                    "/screen/sp500-oe-yield/rebuild",
                    "app.main.screen_build",
                    lambda: {
                        "universe": "sp500",
                        "count": 1,
                        "skipped": 0,
                        "built_at": "2026-12-21T00:00:00+00:00",
                        "stale": False,
                        "error": None,
                    },
                    headers={"Authorization": "Bearer test-token"},
                )
            )
        self.assertTrue(started)
        self.assertEqual(health_resp.status_code, 200)
        self.assertLess(elapsed, 1.0)
        self.assertTrue(still_running)
        self.assertEqual(slow_resp.status_code, 200)


if __name__ == "__main__":
    unittest.main()
