"""Tests for cached fiscal year-end closing prices (#458)."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import unittest
from datetime import UTC, date, datetime
from pathlib import Path
from unittest import mock

import httpx

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import quote


def _ts(iso_date: str) -> int:
    d = date.fromisoformat(iso_date)
    return int(datetime(d.year, d.month, d.day, 21, 0, tzinfo=UTC).timestamp())


def _yahoo_daily_payload(
    entries: list[tuple[str, float | None]],
    *,
    adjcloses: list[float | None] | None = None,
) -> dict:
    timestamps = [_ts(d) for d, _ in entries]
    closes = [p for _, p in entries]
    indicators: dict = {"quote": [{"close": closes}]}
    if adjcloses is not None:
        indicators["adjclose"] = [{"adjclose": adjcloses}]
    return {
        "chart": {
            "result": [
                {
                    "meta": {"symbol": "AAPL"},
                    "timestamp": timestamps,
                    "indicators": indicators,
                }
            ]
        }
    }


def _make_client(payload_or_exc, calls: list[str]):
    class _Resp:
        def __init__(self, data):
            self._data = data

        def raise_for_status(self):
            return None

        def json(self):
            return self._data

    class _Client:
        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, *args, **kwargs):
            calls.append(url)
            if isinstance(payload_or_exc, Exception):
                raise payload_or_exc
            return _Resp(payload_or_exc)

    return _Client


class TestFiscalYearEndPrices(unittest.TestCase):
    def setUp(self):
        quote.clear_mem_cache()
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self._cache_patch = mock.patch.object(quote, "_CACHE_DIR", Path(self._tmp.name))
        self._cache_patch.start()
        self.addCleanup(self._cache_patch.stop)

    def tearDown(self):
        quote.clear_mem_cache()

    def test_cache_miss_then_mem_and_disk_cache_hit(self):
        calls: list[str] = []
        payload = _yahoo_daily_payload(
            [
                ("2023-12-29", 192.53),
                ("2024-12-31", 250.42),
            ]
        )
        with mock.patch.object(quote.httpx, "Client", _make_client(payload, calls)):
            first = quote.fiscal_year_end_prices("AAPL", [2023, 2024])
            second = quote.fiscal_year_end_prices("aapl", [2024, 2023])
        self.assertEqual(first, {"2023": 192.53, "2024": 250.42})
        self.assertEqual(second, first)
        self.assertEqual(len(calls), 1)

        quote.clear_mem_cache()
        with mock.patch.object(quote.httpx, "Client", _make_client(payload, calls)):
            third = quote.fiscal_year_end_prices("AAPL", [2023, 2024])
        self.assertEqual(third, first)
        self.assertEqual(len(calls), 1)

    def test_missing_year_omitted_and_upstream_failure_returns_empty(self):
        calls: list[str] = []
        partial = _yahoo_daily_payload([("2024-12-31", 250.42)])
        with mock.patch.object(quote.httpx, "Client", _make_client(partial, calls)):
            result = quote.fiscal_year_end_prices("AAPL", [2020, 2024])
        self.assertEqual(result, {"2024": 250.42})

        fail_calls: list[str] = []
        with (
            mock.patch.object(
                quote.httpx,
                "Client",
                _make_client(httpx.ConnectError("down"), fail_calls),
            ),
            self.assertLogs("app.quote", level="WARNING") as cm,
        ):
            failed = quote.fiscal_year_end_prices("FAIL", [2024])
        self.assertEqual(failed, {})
        self.assertEqual(len(fail_calls), 2)
        self.assertTrue(any("FAIL" in msg for msg in cm.output), cm.output)

    def test_split_alignment_uses_quote_close_not_adjclose(self):
        calls: list[str] = []
        payload = _yahoo_daily_payload(
            [
                ("2023-12-29", 50.0),
                ("2024-12-31", 125.0),
            ],
            adjcloses=[48.1, 124.5],
        )
        with mock.patch.object(quote.httpx, "Client", _make_client(payload, calls)):
            prices = quote.fiscal_year_end_prices("NVDA", [2023, 2024])
        self.assertEqual(prices, {"2023": 50.0, "2024": 125.0})

    def test_mem_cache_bounded_by_max_entries(self):
        with mock.patch.object(quote, "_FY_PRICES_MEM_MAX_ENTRIES", 2):
            quote._put_fy_prices_mem("A:2024=2024-12-31", {"2024": 10.0}, time.time())
            quote._put_fy_prices_mem("B:2024=2024-12-31", {"2024": 20.0}, time.time())
            quote._put_fy_prices_mem("C:2024=2024-12-31", {"2024": 30.0}, time.time())
        self.assertEqual(
            list(quote._fy_prices_mem.keys()),
            ["B:2024=2024-12-31", "C:2024=2024-12-31"],
        )

    def test_stale_disk_cache_fallback_and_custom_period_ends(self):
        targets = {"2025": date(2025, 9, 27)}
        cache_path = Path(self._tmp.name) / "AAPL.fy_prices.json"
        cache_path.write_text(
            json.dumps({"targets": {"2025": "2025-09-27"}, "prices": {"2025": 230.15}}),
            encoding="utf-8",
        )
        stale_ts = time.time() - quote._CACHE_TTL_S - 60
        os.utime(cache_path, (stale_ts, stale_ts))

        calls: list[str] = []
        with (
            mock.patch.object(
                quote.httpx,
                "Client",
                _make_client(httpx.ConnectError("down"), calls),
            ),
            self.assertLogs("app.quote", level="WARNING"),
        ):
            prices = quote.fiscal_year_end_prices(
                "AAPL", [2025], period_ends=targets
            )
        self.assertEqual(prices, {"2025": 230.15})

    def test_rejects_traversal_ticker(self):
        self.assertEqual(quote.fiscal_year_end_prices("../etc/passwd", [2024]), {})

    def test_partial_disk_cache_fetches_only_missing_years_and_merges(self):
        first_payload = _yahoo_daily_payload(
            [("2023-12-29", 192.53), ("2024-12-31", 250.42)]
        )
        calls: list[tuple[str, dict]] = []

        class _Resp:
            def __init__(self, data):
                self._data = data

            def raise_for_status(self):
                return None

            def json(self):
                return self._data

        class _Client:
            def __init__(self, *args, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def get(self, url, params=None, **kwargs):
                calls.append((url, dict(params or {})))
                if len(calls) == 1:
                    return _Resp(first_payload)
                return _Resp(_yahoo_daily_payload([("2025-12-31", 271.10)]))

        with mock.patch.object(quote.httpx, "Client", _Client):
            first = quote.fiscal_year_end_prices("AAPL", [2023, 2024])
            quote.clear_mem_cache()
            second = quote.fiscal_year_end_prices("AAPL", [2023, 2024, 2025])

        self.assertEqual(first, {"2023": 192.53, "2024": 250.42})
        self.assertEqual(second, {"2023": 192.53, "2024": 250.42, "2025": 271.10})
        self.assertEqual(len(calls), 2)
        second_start = datetime.fromtimestamp(calls[1][1]["period1"], tz=UTC).date()
        self.assertGreaterEqual(second_start, date(2025, 12, 20))

        quote.clear_mem_cache()
        with mock.patch.object(quote.httpx, "Client", _Client):
            third = quote.fiscal_year_end_prices("AAPL", [2023, 2024, 2025])
        self.assertEqual(third, second)
        self.assertEqual(len(calls), 2)

    def test_inflight_coalescing_deduplicates_concurrent_fy_requests(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor

        started = threading.Event()
        release = threading.Event()
        calls: list[str] = []
        payload = _yahoo_daily_payload([("2024-12-31", 250.42)])

        class _Resp:
            def raise_for_status(self):
                return None

            def json(self):
                return payload

        class _Client:
            def __init__(self, *args, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def get(self, url, *args, **kwargs):
                calls.append(url)
                started.set()
                release.wait(timeout=2.0)
                return _Resp()

        with (
            mock.patch.object(quote.httpx, "Client", _Client),
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            f1 = pool.submit(quote.fiscal_year_end_prices, "AAPL", [2024])
            self.assertTrue(started.wait(timeout=2.0))
            f2 = pool.submit(quote.fiscal_year_end_prices, "AAPL", [2024])
            time.sleep(0.05)
            release.set()
            r1 = f1.result(timeout=2.0)
            r2 = f2.result(timeout=2.0)

        self.assertEqual(r1, {"2024": 250.42})
        self.assertEqual(r2, {"2024": 250.42})
        self.assertEqual(len(calls), 1)

    def test_429_triggers_cooldown_and_skips_query2_and_subsequent_yahoo_calls(self):
        calls: list[str] = []

        class _Resp429:
            def __init__(self):
                self.status_code = 429
                self.headers = {"Retry-After": "120"}

            def raise_for_status(self):
                raise httpx.HTTPStatusError(
                    "429 Too Many Requests",
                    request=httpx.Request("GET", "https://query1.finance.yahoo.com"),
                    response=httpx.Response(429, headers=self.headers),
                )

        class _Client:
            def __init__(self, *args, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def get(self, url, *args, **kwargs):
                calls.append(url)
                return _Resp429()

        with (
            mock.patch.object(quote.httpx, "Client", _Client),
            self.assertLogs("app.quote", level="WARNING") as cm,
        ):
            first = quote.fiscal_year_end_prices("AAPL", [2024])
            second = quote.fiscal_year_end_prices("MSFT", [2024])

        self.assertEqual(first, {})
        self.assertEqual(second, {})
        self.assertEqual(len(calls), 1)
        self.assertTrue(any("429" in msg for msg in cm.output), cm.output)

    def test_fy_chart_populates_previous_close_only_from_previous_close_meta(self):
        payload = _yahoo_daily_payload([("2024-12-31", 250.42)])
        payload["chart"]["result"][0]["meta"] = {
            "symbol": "AAPL",
            "previousClose": 255.10,
            "chartPreviousClose": 12.34,
            "regularMarketTime": _ts("2025-01-02"),
        }
        calls: list[str] = []
        with mock.patch.object(quote.httpx, "Client", _make_client(payload, calls)):
            fy_prices = quote.fiscal_year_end_prices("AAPL", [2024])
            prev = quote.previous_close("AAPL")

        self.assertEqual(fy_prices, {"2024": 250.42})
        self.assertEqual(prev, {"price": 255.10, "as_of": "2025-01-02"})
        self.assertEqual(len(calls), 1)

        quote.clear_mem_cache()
        no_prev = _yahoo_daily_payload([("2024-12-31", 250.42)])
        no_prev["chart"]["result"][0]["meta"] = {
            "symbol": "MSFT",
            "chartPreviousClose": 42.00,
        }
        calls2: list[str] = []
        with mock.patch.object(quote.httpx, "Client", _make_client(no_prev, calls2)):
            quote.fiscal_year_end_prices("MSFT", [2024])
        self.assertIsNone(quote._read_disk("MSFT", max_age_s=None))

    def test_recent_splits_mem_cache_skips_second_disk_or_network_hit(self):
        payload = {
            "chart": {
                "result": [
                    {
                        "meta": {"symbol": "NVDA", "previousClose": 135.0},
                        "events": {
                            "splits": {
                                "1717977600": {
                                    "date": 1717977600,
                                    "numerator": 10.0,
                                    "denominator": 1.0,
                                }
                            }
                        },
                    }
                ]
            }
        }
        calls: list[str] = []
        with mock.patch.object(quote.httpx, "Client", _make_client(payload, calls)):
            first = quote.recent_splits("NVDA")
            second = quote.recent_splits("nvda")
            prev = quote.previous_close("NVDA")

        self.assertEqual(first, [quote.Split(date(2024, 6, 10), 10.0)])
        self.assertEqual(second, first)
        assert prev is not None
        self.assertEqual(prev["price"], 135.0)
        self.assertEqual(len(calls), 1)
