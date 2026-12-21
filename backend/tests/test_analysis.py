import os
import unittest
import unittest.mock
from pathlib import Path
from typing import Unpack
from unittest import mock
from urllib.parse import urlsplit

import httpx
from fastapi.testclient import TestClient

from app.cli import main as cli_main
from app.main import app
from app.metrics import (
    LOCKED_LABELS,
    SCHEMA_VERSION,
    TREASURY_LABEL,
    StatementRow,
    build_table,
    compute_year,
)
from app.sources import analyze
from tests.narrow import number


class TestMetrics(unittest.TestCase):
    def test_locked_labels_include_treasury(self):
        self.assertEqual(len(LOCKED_LABELS), 40)
        self.assertIn("Net Tangible Asset Value per Share", LOCKED_LABELS)
        self.assertIn(
            "Net Tangible Asset Value per Share / Last Close Price", LOCKED_LABELS
        )
        self.assertIn("Last Close Price / Owner Earnings per Share", LOCKED_LABELS)
        self.assertIn("Last Close Price / Revenue per Share", LOCKED_LABELS)
        self.assertIn("Shares Outstanding", LOCKED_LABELS)
        self.assertIn("Owner Earnings / Last Close Price", LOCKED_LABELS)
        self.assertIn(TREASURY_LABEL, LOCKED_LABELS)
        self.assertEqual(LOCKED_LABELS[0], "Owner Earnings / Last Close Price")
        self.assertEqual(LOCKED_LABELS[-1], TREASURY_LABEL)
        self.assertEqual(LOCKED_LABELS[-2], "30 Year Treasury (DGS30)")

    def test_compute_and_table(self):
        stmt: StatementRow = {
            "revenue": 100,
            "net_income": 10,
            "equity": 50,
            "assets": 200,
            "total_liabilities": 150,
            "debt": 40,
            "owner_earnings": 20,
            "dividends": 5,
            "shares": 10,
            "cash": 8,
        }
        year = compute_year(stmt, 0.05, previous_close=100.0)
        self.assertAlmostEqual(number(year["Net Income / Revenue"]), 0.1)
        self.assertAlmostEqual(number(year["Shares Outstanding"]), 10)
        self.assertAlmostEqual(number(year["Owner Earnings per Share"]), 2.0)
        self.assertAlmostEqual(number(year["Owner Earnings / Last Close Price"]), 0.02)
        self.assertAlmostEqual(number(year["Cash per Share / Last Close Price"]), 0.008)
        self.assertAlmostEqual(number(year["Revenue per Share / Last Close Price"]), 0.1)
        self.assertAlmostEqual(number(year["Dividends per Share / Last Close Price"]), 0.005)
        self.assertAlmostEqual(number(year["Net Income per Share / Last Close Price"]), 0.01)
        self.assertAlmostEqual(number(year["Assets per Share / Last Close Price"]), 0.2)
        self.assertAlmostEqual(number(year["Equity per Share / Last Close Price"]), 0.05)
        self.assertAlmostEqual(number(year[TREASURY_LABEL]), 40.0)
        self.assertAlmostEqual(number(year["30 Year Treasury (DGS30)"]), 0.05)
        rows = build_table([2024], {2024: stmt}, {2024: 0.05}, previous_close=100.0)
        self.assertEqual(len(rows), 40)
        self.assertEqual(rows[0]["metric"], "Owner Earnings / Last Close Price")
        self.assertEqual(rows[0]["values"]["2024"], "2.00%")
        self.assertAlmostEqual(rows[0]["raw"]["2024"], 0.02)
        ni_rev = next(r for r in rows if r["metric"] == "Net Income / Revenue")
        self.assertEqual(ni_rev["values"]["2024"], "10.0%")
        self.assertAlmostEqual(ni_rev["raw"]["2024"], 0.1)
        yield_row = next(r for r in rows if r["metric"] == "Owner Earnings / Last Close Price")
        self.assertEqual(yield_row["values"]["2024"], "2.00%")
        self.assertAlmostEqual(yield_row["raw"]["2024"], 0.02)
        cash_yield = next(r for r in rows if r["metric"] == "Cash per Share / Last Close Price")
        self.assertEqual(cash_yield["values"]["2024"], "0.80%")
        self.assertAlmostEqual(cash_yield["raw"]["2024"], 0.008)
        shares_row = next(r for r in rows if r["metric"] == "Shares Outstanding")
        self.assertEqual(shares_row["values"]["2024"], "10")
        self.assertAlmostEqual(shares_row["raw"]["2024"], 10)
        treasury = next(r for r in rows if r["metric"] == TREASURY_LABEL)
        self.assertTrue(treasury["values"]["2024"].startswith("$"))
        self.assertAlmostEqual(treasury["raw"]["2024"], 40.0)
        dgs30 = next(r for r in rows if r["metric"] == "30 Year Treasury (DGS30)")
        self.assertEqual(dgs30["values"]["2024"], "5.00%")
        self.assertAlmostEqual(dgs30["raw"]["2024"], 0.05)

    def test_owner_earnings_yield_missing_close(self):
        stmt: StatementRow = {
            "revenue": 100,
            "net_income": 10,
            "equity": 50,
            "assets": 200,
            "total_liabilities": 150,
            "debt": 40,
            "owner_earnings": 20,
            "dividends": 5,
            "shares": 10,
            "cash": 8,
        }
        year = compute_year(stmt, 0.05, previous_close=None)
        self.assertIsNone(year["Owner Earnings / Last Close Price"])
        rows = build_table([2024], {2024: stmt}, {2024: 0.05})
        yield_row = next(r for r in rows if r["metric"] == "Owner Earnings / Last Close Price")
        self.assertEqual(yield_row["values"]["2024"], "—")

    def test_owner_earnings_yield_missing_owner_earnings(self):
        stmt: StatementRow = {
            "revenue": 100,
            "net_income": 10,
            "equity": 50,
            "assets": 200,
            "total_liabilities": 150,
            "debt": 40,
            "owner_earnings": None,
            "dividends": 5,
            "shares": 10,
            "cash": 8,
        }
        year = compute_year(stmt, 0.05, previous_close=100.0)
        self.assertIsNone(year["Owner Earnings / Last Close Price"])
        rows = build_table(
            [2024], {2024: stmt}, {2024: 0.05}, previous_close=100.0
        )
        yield_row = next(r for r in rows if r["metric"] == "Owner Earnings / Last Close Price")
        self.assertEqual(yield_row["values"]["2024"], "—")

    def _ntav_stmt(self, **overrides: Unpack[StatementRow]) -> StatementRow:
        stmt: StatementRow = {
            "revenue": 100,
            "net_income": 10,
            "equity": 50,
            "assets": 200,
            "total_liabilities": 150,
            "debt": 40,
            "owner_earnings": 20,
            "dividends": 5,
            "shares": 10,
            "cash": 8,
            "stockholders_equity": 50,
            "goodwill": 10,
            "intangibles_ex_goodwill": 5,
            "preferred_stock": 5,
        }
        stmt.update(overrides)
        return stmt

    def test_net_tangible_asset_value_normal_year(self):
        year = compute_year(self._ntav_stmt(), 0.05, previous_close=100.0)
        self.assertAlmostEqual(number(year["Net Tangible Asset Value per Share"]), 3.0)
        self.assertAlmostEqual(
            number(year["Net Tangible Asset Value per Share / Last Close Price"]), 0.03
        )
        self.assertAlmostEqual(number(year["Last Close Price / Owner Earnings per Share"]), 50.0)
        self.assertAlmostEqual(number(year["Last Close Price / Cash per Share"]), 125.0)
        self.assertAlmostEqual(number(year["Last Close Price / Net Income per Share"]), 100.0)
        self.assertAlmostEqual(number(year["Last Close Price / Equity per Share"]), 20.0)
        self.assertAlmostEqual(number(year["Last Close Price / Assets per Share"]), 5.0)
        self.assertAlmostEqual(number(year["Last Close Price / Revenue per Share"]), 10.0)
        rows = build_table([2024], {2024: self._ntav_stmt()}, {2024: 0.05}, previous_close=100.0)
        ntav = next(r for r in rows if r["metric"] == "Net Tangible Asset Value per Share")
        self.assertEqual(ntav["values"]["2024"], "$3.00")
        multiple = next(
            r for r in rows if r["metric"] == "Last Close Price / Owner Earnings per Share"
        )
        self.assertEqual(multiple["values"]["2024"], "50.00x")

    def test_net_tangible_asset_value_missing_goodwill_is_zero(self):
        year = compute_year(
            self._ntav_stmt(goodwill=None), 0.05, previous_close=100.0
        )
        self.assertAlmostEqual(number(year["Net Tangible Asset Value per Share"]), 4.0)

    def test_net_tangible_asset_value_missing_equity_is_blank(self):
        year = compute_year(
            self._ntav_stmt(stockholders_equity=None), 0.05, previous_close=100.0
        )
        self.assertIsNone(year["Net Tangible Asset Value per Share"])
        self.assertIsNone(year["Net Tangible Asset Value per Share / Last Close Price"])
        rows = build_table(
            [2024],
            {2024: self._ntav_stmt(stockholders_equity=None)},
            {2024: 0.05},
            previous_close=100.0,
        )
        ntav = next(r for r in rows if r["metric"] == "Net Tangible Asset Value per Share")
        self.assertEqual(ntav["values"]["2024"], "—")

    def test_net_tangible_asset_value_negative_stays_negative(self):
        year = compute_year(
            self._ntav_stmt(stockholders_equity=10, goodwill=30),
            0.05,
            previous_close=100.0,
        )
        self.assertAlmostEqual(number(year["Net Tangible Asset Value per Share"]), -3.0)
        rows = build_table(
            [2024],
            {2024: self._ntav_stmt(stockholders_equity=10, goodwill=30)},
            previous_close=100.0,
        )
        ntav = next(r for r in rows if r["metric"] == "Net Tangible Asset Value per Share")
        self.assertEqual(ntav["values"]["2024"], "-$3.00")


class TestAnalysis(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_health_endpoint(self):
        response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["status"], "healthy")
        self.assertIn("message", body)
        self.assertIn("commit", body)

    def test_health_reports_render_commit(self):
        with unittest.mock.patch.dict(os.environ, {"RENDER_GIT_COMMIT": "abc123"}):
            body = self.client.get("/health").json()
        self.assertEqual(body["commit"], "abc123")

    def test_analyze_ticker_endpoint(self):
        years = ["2024", "2023", "2022", "2021", "2020"]
        fake = {
            "ticker": "AAPL",
            "years": years,
            "rows": [
                {
                    "metric": m,
                    "values": {
                        y: ("1.0%" if i < 14 else "$1.00") for y in years
                    },
                    "raw": {y: (0.01 if i < 14 else 1.0) for y in years},
                }
                for i, m in enumerate(LOCKED_LABELS)
            ],
            "source": "edgar",
            "status": "success",
            "message": "mocked",
            "treasury_label": TREASURY_LABEL,
        }
        with mock.patch("app.main.analyze", return_value=fake) as mocked:
            response = self.client.get("/analyze/AAPL")
            self.assertEqual(response.status_code, 200)
            body = response.json()
            self.assertEqual(body["ticker"], "AAPL")
            self.assertEqual(len(body["rows"]), 40)
            self.assertEqual([r["metric"] for r in body["rows"]], LOCKED_LABELS)
            self.assertIn("raw", body["rows"][0])
            self.assertNotIn("timings", body)
            mocked.assert_called_once_with("AAPL", include_timings=False)

    def test_analyze_ticker_invalid_ticker(self):
        response = self.client.get("/analyze/!!!")
        self.assertEqual(response.status_code, 400)
        self.assertIn("detail", response.json())

    def test_analyze_unknown_ticker_detail(self):
        with (
            mock.patch.dict(os.environ, {"HAYSTACK_PREFER_FIXTURE": ""}, clear=False),
            mock.patch(
                "app.edgar.resolve_cik",
                side_effect=ValueError("unknown ticker / no CIK for ZZZZQ"),
            ),
            mock.patch("app.fred.latest_dgs30", side_effect=RuntimeError("no fred")),
            mock.patch("app.quote.previous_close", return_value=None),
        ):
            response = self.client.get("/analyze/ZZZZQ")
        self.assertEqual(response.status_code, 400)
        detail = response.json()["detail"].lower()
        self.assertIn("unknown ticker", detail)
        self.assertNotIn("no annual 10-k facts", detail)

    def test_analyze_known_ticker_no_annual_10k_detail(self):
        empty_facts = {"cik": 1234567, "entityName": "No 10-K Corp", "facts": {"us-gaap": {}}}
        with (
            mock.patch.dict(os.environ, {"HAYSTACK_PREFER_FIXTURE": ""}, clear=False),
            mock.patch("app.edgar.resolve_cik", return_value="1234567"),
            mock.patch("app.edgar.fetch_companyfacts", return_value=empty_facts),
            mock.patch("app.edgar.predecessor_ciks", return_value=[]),
            mock.patch("app.share_classes.apply"),
            mock.patch("app.fred.latest_dgs30", side_effect=RuntimeError("no fred")),
            mock.patch("app.quote.previous_close", return_value=None),
        ):
            response = self.client.get("/analyze/NO10K")
        self.assertEqual(response.status_code, 400)
        detail = response.json()["detail"].lower()
        self.assertIn("ticker found, no annual 10-k facts", detail)
        self.assertNotIn("unknown ticker", detail)

    def test_analyze_known_ticker_missing_companyfacts_detail(self):
        with (
            mock.patch.dict(os.environ, {"HAYSTACK_PREFER_FIXTURE": ""}, clear=False),
            mock.patch("app.edgar.resolve_cik", return_value="1234567"),
            mock.patch(
                "app.edgar.fetch_companyfacts",
                side_effect=ValueError("unknown ticker / no companyfacts"),
            ),
            mock.patch("app.fred.latest_dgs30", side_effect=RuntimeError("no fred")),
            mock.patch("app.quote.previous_close", return_value=None),
        ):
            response = self.client.get("/analyze/NO10K")
        self.assertEqual(response.status_code, 400)
        detail = response.json()["detail"].lower()
        self.assertIn("ticker found, no annual 10-k facts", detail)
        self.assertNotIn("unknown ticker", detail)

    def test_analyze_fixture_query(self):
        fake = {
            "ticker": "AAPL",
            "years": ["2024"],
            "rows": [
                {
                    "metric": m,
                    "values": {"2024": "1.0%"},
                    "raw": {"2024": 0.01},
                }
                for m in LOCKED_LABELS
            ],
            "source": "edgar",
            "status": "success",
            "message": "mocked live",
            "treasury_label": TREASURY_LABEL,
        }
        with (
            mock.patch.dict(os.environ, {"HAYSTACK_PREFER_FIXTURE": ""}, clear=False),
            mock.patch("app.main.analyze", return_value=fake) as mocked,
        ):
            response = self.client.get("/analyze/AAPL?fixture=1")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["source"], "edgar")
            mocked.assert_called_once_with("AAPL", include_timings=False)

    def test_analyze_env_force_fixture(self):
        with mock.patch.dict(os.environ, {"HAYSTACK_PREFER_FIXTURE": "1"}):
            response = self.client.get("/analyze/AAPL")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json()["source"], "fixture")
            self.assertIn("raw", response.json()["rows"][0])

    def test_analyze_debug_timings_query(self):
        with mock.patch.dict(
            os.environ,
            {"HAYSTACK_PREFER_FIXTURE": "1", "HAYSTACK_ANALYZE_TIMINGS": ""},
            clear=False,
        ):
            response = self.client.get("/analyze/AAPL?debug=1")
            self.assertEqual(response.status_code, 200)
            body = response.json()
            self.assertEqual(body["source"], "fixture")
            timings = body["timings"]
            self.assertTrue(timings["cache_hit"])
            for key in (
                "cache_hit",
                "cache_source",
                "facts_ms",
                "metrics_ms",
                "quote_ms",
                "total_ms",
            ):
                self.assertIn(key, timings)

    def test_contract_endpoint(self):
        response = self.client.get("/contract")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["schema_version"], SCHEMA_VERSION)
        self.assertEqual(body["labels"], LOCKED_LABELS)
        self.assertEqual(body["row_count"], 40)
        self.assertEqual(len(body["groups"]), 6)
        flat = [label for g in body["groups"] for label in g["labels"]]
        self.assertEqual(flat, LOCKED_LABELS)


class TestSourcesFixture(unittest.TestCase):
    def test_analyze_prefer_fixture(self):
        payload = analyze("AAPL", prefer_fixture=True)
        self.assertEqual(payload["source"], "fixture")
        self.assertEqual(payload["company_name"], "Apple Inc.")
        self.assertEqual(len(payload["rows"]), 40)
        self.assertEqual(payload["previous_close"], 100.0)
        self.assertIn("raw", payload["rows"][0])
        self.assertNotIn("timings", payload)
        yield_row = next(
            r for r in payload["rows"] if r["metric"] == "Owner Earnings / Last Close Price"
        )
        self.assertNotEqual(yield_row["values"][payload["years"][0]], "—")

    def test_ntav_gap_names_missing_tags(self):
        statement = {
            "revenue": 1,
            "net_income": 1,
            "equity": 1,
            "assets": 1,
            "total_liabilities": 1,
            "debt": 1,
            "owner_earnings": 1,
            "dividends": 1,
            "shares": 1,
            "cash": 1,
            "stockholders_equity": None,
            "goodwill": None,
            "intangibles_ex_goodwill": 0,
            "preferred_stock": 1,
        }
        with (
            mock.patch(
                "app.edgar.statements_for_ticker",
                return_value=([2024], {2024: statement}, "1", "Co"),
            ),
            mock.patch("app.fred.treasury_for_years", return_value={2024: 0.04}),
            mock.patch("app.fred.latest_dgs30", side_effect=RuntimeError("no fred")),
            mock.patch(
                "app.quote.previous_close",
                return_value={"price": 10, "as_of": "2024-01-01"},
            ),
        ):
            payload = analyze("ZZZ", prefer_fixture=False)
        message = payload["message"]
        self.assertIn("StockholdersEquity", message)
        self.assertIn("Goodwill", message)
        self.assertNotIn("IntangibleAssetsNetExcludingGoodwill", message)
        self.assertNotIn("PreferredStockValue", message)
        ntav = next(
            r for r in payload["rows"] if r["metric"] == "Net Tangible Asset Value per Share"
        )
        self.assertEqual(ntav["values"]["2024"], "—")

    def test_analyze_fixture_timings(self):
        payload = analyze("AAPL", prefer_fixture=True, include_timings=True)
        timings = payload["timings"]
        self.assertTrue(timings["cache_hit"])
        self.assertIsNone(timings["cache_source"])
        for key in ("facts_ms", "metrics_ms", "quote_ms", "total_ms"):
            self.assertIn(key, timings)
            self.assertIsInstance(timings[key], float)


class TestQuote(unittest.TestCase):
    def setUp(self):
        import tempfile

        from app import quote as quote_mod

        self._tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmpdir.cleanup)
        self._orig_dir = quote_mod._CACHE_DIR
        quote_mod._CACHE_DIR = Path(self._tmpdir.name)
        quote_mod._mem.clear()
        quote_mod._inflight.clear()
        self.addCleanup(self._restore)

    def _restore(self):
        from app import quote as quote_mod

        quote_mod._CACHE_DIR = self._orig_dir
        quote_mod._mem.clear()
        quote_mod._inflight.clear()

    def _yahoo_client(self, price: float, *, calls: list):
        fake = {
            "chart": {
                "result": [
                    {
                        "meta": {
                            "previousClose": price,
                            "regularMarketTime": 1757001600,
                        }
                    }
                ]
            }
        }

        class _Resp:
            def raise_for_status(self):
                return None

            def json(self):
                return fake

        class _Client:
            def __init__(self, *args, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def get(self, *args, **kwargs):
                calls.append(1)
                return _Resp()

        return _Client

    def _client_by_url(self, *, yahoo, nasdaq, cnbc="ok", calls: list):
        class _Yahoo403:
            def raise_for_status(self):
                raise httpx.HTTPStatusError(
                    "forbidden",
                    request=httpx.Request("GET", "https://query1.finance.yahoo.com"),
                    response=httpx.Response(403),
                )

            def json(self):
                return {}

        class _YahooEmpty:
            def raise_for_status(self):
                return None

            def json(self):
                return {"chart": {"result": []}}

        class _YahooNullPrevious:
            def raise_for_status(self):
                return None

            def json(self):
                return {
                    "chart": {
                        "result": [
                            {
                                "meta": {
                                    "previousClose": None,
                                    "chartPreviousClose": 319.97,
                                    "regularMarketTime": 1757001600,
                                }
                            }
                        ]
                    }
                }

        class _NasdaqOk:
            def raise_for_status(self):
                return None

            def json(self):
                return {
                    "data": {
                        "summaryData": {
                            "PreviousClose": {"value": "$319.97"}
                        }
                    }
                }

        class _Nasdaq403:
            def raise_for_status(self):
                raise httpx.HTTPStatusError(
                    "403",
                    request=httpx.Request("GET", "https://api.nasdaq.com"),
                    response=httpx.Response(403),
                )

        class _CnbcOk:
            def raise_for_status(self):
                return None

            def json(self):
                return {
                    "FormattedQuoteResult": {
                        "FormattedQuote": [
                            {
                                "symbol": "AAPL",
                                "code": 0,
                                "previous_day_closing": "352.45",
                                "last_time": "2026-11-19T16:00:00.000-0500",
                            }
                        ]
                    }
                }

        yahoo_map = {
            "403": _Yahoo403,
            "empty": _YahooEmpty,
            "chartPreviousClose": _YahooNullPrevious,
        }
        nasdaq_map = {"ok": _NasdaqOk, "403": _Nasdaq403}
        cnbc_map = {"ok": _CnbcOk}

        class _Client:
            def __init__(self, *args, **kwargs):
                self.headers = kwargs.get("headers") or {}

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def get(self, url, *args, **kwargs):
                calls.append((url, dict(self.headers)))
                if "yahoo.com" in url:
                    return yahoo_map[yahoo]()
                if "nasdaq.com" in url:
                    return nasdaq_map[nasdaq]()
                if urlsplit(url).hostname == "quote.cnbc.com":
                    return cnbc_map[cnbc]()
                raise AssertionError(url)

        return _Client

    def test_previous_close_yahoo_403_falls_back_to_nasdaq(self):
        from app.quote import previous_close

        calls: list = []
        with mock.patch(
            "app.quote.httpx.Client",
            self._client_by_url(yahoo="403", nasdaq="ok", calls=calls),
        ):
            quote = previous_close("AAPL")
        self.assertIsNotNone(quote)
        assert quote is not None
        self.assertEqual(quote["price"], 319.97)
        self.assertIsNone(quote["as_of"])
        self.assertTrue(any("yahoo.com" in c[0] for c in calls))
        nasdaq_calls = [c for c in calls if "nasdaq.com" in c[0]]
        self.assertEqual(len(nasdaq_calls), 1)
        headers = nasdaq_calls[0][1]
        self.assertIn("Mozilla", headers.get("User-Agent", ""))
        self.assertEqual(headers.get("Accept"), "application/json")
        self.assertEqual(headers.get("Origin"), "https://www.nasdaq.com")
        self.assertEqual(headers.get("Referer"), "https://www.nasdaq.com")

    def test_previous_close_yahoo_empty_falls_back_to_nasdaq(self):
        from app.quote import previous_close

        calls: list = []
        with mock.patch(
            "app.quote.httpx.Client",
            self._client_by_url(yahoo="empty", nasdaq="ok", calls=calls),
        ):
            quote = previous_close("AAPL")
        self.assertIsNotNone(quote)
        assert quote is not None
        self.assertEqual(quote["price"], 319.97)
        self.assertIsNone(quote["as_of"])

    def test_previous_close_parses_chart_previous_close_when_previous_close_null(self):
        from app.quote import previous_close

        calls: list = []
        with mock.patch(
            "app.quote.httpx.Client",
            self._client_by_url(
                yahoo="chartPreviousClose", nasdaq="ok", calls=calls
            ),
        ):
            quote = previous_close("AAPL")
        self.assertIsNotNone(quote)
        assert quote is not None
        self.assertEqual(quote["price"], 319.97)
        self.assertEqual(quote["as_of"], "2025-09-04")
        self.assertTrue(all("nasdaq.com" not in c[0] for c in calls))

    def test_previous_close_parses_yahoo_meta(self):
        from app.quote import previous_close

        calls: list = []
        with mock.patch("app.quote.httpx.Client", self._yahoo_client(227.16, calls=calls)):
            quote = previous_close("AAPL")
        self.assertIsNotNone(quote)
        assert quote is not None
        self.assertEqual(quote["price"], 227.16)
        self.assertEqual(quote["as_of"], "2025-09-04")
        self.assertEqual(len(calls), 1)

    def test_previous_close_cached_second_call_skips_yahoo(self):
        from app.quote import previous_close

        calls: list = []
        with mock.patch("app.quote.httpx.Client", self._yahoo_client(227.16, calls=calls)):
            first = previous_close("AAPL")
            second = previous_close("AAPL")
        self.assertEqual(first, second)
        self.assertEqual(len(calls), 1)

    def test_previous_close_yahoo_and_nasdaq_403_falls_back_to_cnbc(self):
        from app.quote import previous_close

        calls: list = []
        with mock.patch(
            "app.quote.httpx.Client",
            self._client_by_url(yahoo="403", nasdaq="403", cnbc="ok", calls=calls),
        ):
            quote = previous_close("AAPL")
        self.assertIsNotNone(quote)
        assert quote is not None
        self.assertEqual(quote["price"], 352.45)
        self.assertEqual(quote["as_of"], "2026-11-19")
        self.assertTrue(any(urlsplit(c[0]).hostname == "quote.cnbc.com" for c in calls))


class TestCli(unittest.TestCase):
    def test_contract_local(self):
        self.assertEqual(cli_main(["contract"]), 0)

    def test_analyze_local(self):
        self.assertEqual(cli_main(["analyze", "AAPL", "--local"]), 0)

    def test_analyze_local_invalid(self):
        self.assertEqual(cli_main(["analyze", "!!!", "--local"]), 1)
