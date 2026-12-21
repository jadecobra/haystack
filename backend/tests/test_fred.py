from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from typing import Any, Self
from unittest import mock

from app import fred


class _FakeResponse:
    def __init__(self, *, text: str = "", json_data: dict[str, Any] | None = None) -> None:
        self.text = text
        self._json_data = json_data or {}

    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict[str, Any]:
        return self._json_data


class _FakeClient:
    def __init__(self, response: _FakeResponse, captured: list[dict[str, Any]]) -> None:
        self._response = response
        self._captured = captured

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> bool:
        return False

    def get(self, url: str, params: dict[str, Any] | None = None) -> _FakeResponse:
        self._captured.append({"url": url, "params": params})
        return self._response


class FredFailureCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        with fred._lock:
            self._saved_mem = fred._mem
            self._saved_failed = fred._failed
            self._saved_cache_dir = fred._CACHE_DIR
            self._saved_cache_path = fred._CACHE_PATH
            cache_dir = Path(self._tmp.name)
            fred._CACHE_DIR = cache_dir
            fred._CACHE_PATH = cache_dir / "DGS30.json"
            fred._mem = None
            fred._failed = None
        self._env_patch = mock.patch.dict(os.environ, {}, clear=False)
        self._env_patch.start()
        os.environ.pop("FRED_API_KEY", None)

    def tearDown(self) -> None:
        self._env_patch.stop()
        with fred._lock:
            fred._mem = self._saved_mem
            fred._failed = self._saved_failed
            fred._CACHE_DIR = self._saved_cache_dir
            fred._CACHE_PATH = self._saved_cache_path
        self._tmp.cleanup()

    def test_failed_fetch_is_remembered_without_refetching(self) -> None:
        with (
            mock.patch("app.fred.time.time", return_value=1000.0),
            mock.patch(
                "app.fred._fetch_fred_csv",
                side_effect=RuntimeError("403 forbidden"),
            ) as mock_fetch,
        ):
            with self.assertRaises(RuntimeError):
                fred.latest_dgs30()
            with self.assertRaises(RuntimeError):
                fred.treasury_for_years([2024, 2025])
            with self.assertRaises(RuntimeError):
                fred.latest_dgs30()
            self.assertEqual(mock_fetch.call_count, 1)

    def test_failed_fetch_retries_after_failure_ttl(self) -> None:
        now = 1000.0

        def fake_time() -> float:
            return now

        with (
            mock.patch("app.fred.time.time", side_effect=fake_time),
            mock.patch("app.fred._fetch_fred_csv") as mock_fetch,
        ):
            mock_fetch.side_effect = RuntimeError("403 forbidden")
            with self.assertRaises(RuntimeError):
                fred.latest_dgs30()
            self.assertEqual(mock_fetch.call_count, 1)

            now = 1000.0 + fred._FAILURE_TTL_S - 1.0
            with self.assertRaises(RuntimeError):
                fred.treasury_for_years([2024, 2025])
            self.assertEqual(mock_fetch.call_count, 1)

            now = 1000.0 + fred._FAILURE_TTL_S
            mock_fetch.side_effect = None
            mock_fetch.return_value = {"2024-12-31": 0.045, "2025-12-31": 0.048}
            result = fred.treasury_for_years([2024, 2025])
            self.assertEqual(result, {2024: 0.045, 2025: 0.048})
            self.assertEqual(mock_fetch.call_count, 2)
            self.assertIsNone(fred._failed)

    def test_force_bypasses_cached_failure(self) -> None:
        with (
            mock.patch("app.fred.time.time", return_value=1000.0),
            mock.patch("app.fred._fetch_fred_csv") as mock_fetch,
        ):
            mock_fetch.side_effect = RuntimeError("403 forbidden")
            with self.assertRaises(RuntimeError):
                fred.fetch_dgs30_by_year()
            self.assertEqual(mock_fetch.call_count, 1)

            mock_fetch.side_effect = None
            mock_fetch.return_value = {"2024-12-31": 0.045}
            series = fred.fetch_dgs30_by_year(force=True)
            self.assertEqual(series, {2024: 0.045})
            self.assertEqual(mock_fetch.call_count, 2)
            self.assertIsNone(fred._failed)

    def test_csv_timeout_is_5s_and_api_timeout_is_60s(self) -> None:
        csv_kwargs: list[dict[str, Any]] = []
        csv_requests: list[dict[str, Any]] = []
        csv_response = _FakeResponse(text="observation_date,DGS30\n2025-12-31,4.80\n")

        def make_csv_client(**kwargs: Any) -> _FakeClient:
            csv_kwargs.append(kwargs)
            return _FakeClient(csv_response, csv_requests)

        with mock.patch("app.fred.httpx.Client", side_effect=make_csv_client):
            daily_csv = fred._fetch_fred_csv()

        self.assertEqual(daily_csv, {"2025-12-31": 0.048})
        self.assertEqual(csv_kwargs[0]["timeout"], 5.0)

        api_kwargs: list[dict[str, Any]] = []
        api_requests: list[dict[str, Any]] = []
        api_response = _FakeResponse(
            json_data={"observations": [{"date": "2025-12-31", "value": "4.80"}]}
        )

        def make_api_client(**kwargs: Any) -> _FakeClient:
            api_kwargs.append(kwargs)
            return _FakeClient(api_response, api_requests)

        with mock.patch("app.fred.httpx.Client", side_effect=make_api_client):
            daily_api = fred._fetch_fred_api("test-key")

        self.assertEqual(daily_api, {"2025-12-31": 0.048})
        self.assertEqual(api_kwargs[0]["timeout"], 60.0)


if __name__ == "__main__":
    unittest.main()
