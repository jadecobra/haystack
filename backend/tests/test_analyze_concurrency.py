from __future__ import annotations

import time
import unittest
from unittest import mock

from app import fixture
from app.sources import analyze


class TestAnalyzeConcurrency(unittest.TestCase):
    def test_concurrent_matches_sequential_payload_for_fixture_ticker(self):
        years, statements, treasury = fixture.statements_for("AAPL")
        last_y = max(treasury)
        rate = float(treasury[last_y])
        latest = {
            "rate": rate,
            "pct": round(rate * 100.0, 2),
            "as_of": f"{last_y}-12-31",
        }
        quote_payload = {"price": 227.16, "as_of": f"{last_y}-12-31"}

        def fake_statements(ticker: str, *, meta=None):
            if meta is not None:
                meta["cache_source"] = None
            time.sleep(0.06)
            return list(years), {y: dict(s) for y, s in statements.items()}, "320193", "Apple Inc."

        def fake_latest():
            time.sleep(0.06)
            return dict(latest)

        def fake_treasury(req_years: list[int]):
            return {y: treasury[y] for y in req_years if y in treasury}

        def fake_quote(ticker: str):
            time.sleep(0.06)
            return dict(quote_payload)

        with (
            mock.patch("app.edgar.statements_for_ticker", side_effect=fake_statements),
            mock.patch("app.fred.latest_dgs30", side_effect=fake_latest),
            mock.patch("app.fred.treasury_for_years", side_effect=fake_treasury),
            mock.patch("app.quote.previous_close", side_effect=fake_quote),
        ):
            sequential = analyze("AAPL", _concurrent=False)
            t0 = time.perf_counter()
            concurrent = analyze("AAPL", _concurrent=True)
            elapsed = time.perf_counter() - t0

        self.assertEqual(concurrent, sequential)
        self.assertLess(elapsed, 0.16)

    def test_edgar_error_does_not_wait_for_slow_optional_fetches(self):
        def slow_latest():
            time.sleep(0.5)
            return {"rate": 0.04, "pct": 4.0, "as_of": "2026-01-01"}

        def slow_quote(ticker: str):
            time.sleep(0.5)
            return {"price": 100.0, "as_of": "2026-01-01"}

        with (
            mock.patch("app.edgar.statements_for_ticker", side_effect=ValueError("unknown ticker")),
            mock.patch("app.fred.latest_dgs30", side_effect=slow_latest),
            mock.patch("app.quote.previous_close", side_effect=slow_quote),
        ):
            t0 = time.perf_counter()
            with self.assertRaisesRegex(ValueError, "unknown ticker"):
                analyze("ZZZZQ", _concurrent=True)
            elapsed = time.perf_counter() - t0

        self.assertLess(elapsed, 0.25)
