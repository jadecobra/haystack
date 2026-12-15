from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient

from app import cli, edgar, quote, screen
from app.classification import OE_BASIS_FINANCIAL, is_financial_company
from app.main import app
from app.metrics import StatementRow, compute_year
from app.screen import (
    OE_NOTE_NO_NI,
    build_payload,
    load_universe,
    rank_rows,
    screen_build,
    slice_payload,
    universe_for_slug,
    with_gics,
    write_snapshot,
)
from tests.narrow import number


def _stmt(*, oe: float, shares: float) -> StatementRow:
    return {
        "revenue": 100.0,
        "net_income": 10.0,
        "equity": 50.0,
        "assets": 80.0,
        "total_liabilities": 30.0,
        "debt": 20.0,
        "owner_earnings": oe,
        "dividends": 1.0,
        "shares": shares,
        "cash": 5.0,
    }


class ScreenRankingTests(unittest.TestCase):
    def test_universe_is_sp500_uppercase(self):
        tickers = load_universe()
        self.assertGreaterEqual(len(tickers), 500)
        self.assertLessEqual(len(tickers), 510)
        self.assertEqual(tickers, [t.upper() for t in tickers])
        self.assertIn("AAPL", tickers)
        self.assertNotIn("COLM", tickers)
        self.assertNotIn("UAA", tickers)
        self.assertNotIn("IWM", tickers)

    def test_build_payload_default_sectors_uses_sp1500_gics(self):
        def facts(ticker: str):
            stmt = _stmt(oe=100.0, shares=10.0) | {"debt": 40.0, "debt_state": "positive"}
            return [2024], {2024: stmt}, "1", ticker

        payload = build_payload(
            ["WAL", "COLM"],
            fetch_facts=facts,
            fetch_quote=lambda _t: {"price": 100.0, "as_of": "2026-11-23"},
            built_at="2026-11-23T22:00:00+00:00",
        )
        by_ticker = {row["ticker"]: row for row in payload["rows"]}
        self.assertEqual(by_ticker["WAL"]["sector"], "Financials")
        self.assertEqual(by_ticker["WAL"]["debt_state"], "n/a")
        self.assertEqual(by_ticker["WAL"]["oe_basis_note"], OE_BASIS_FINANCIAL)
        self.assertEqual(by_ticker["COLM"]["sector"], "Consumer Discretionary")
        self.assertEqual(by_ticker["COLM"]["debt_state"], "positive")
        self.assertIsNone(by_ticker["COLM"]["oe_basis_note"])

    def test_yield_matches_analyze_ratio_and_ranks_high_to_low(self):
        stmt = _stmt(oe=200.0, shares=10.0)
        close = 50.0
        expected = compute_year(stmt, None, previous_close=close)[
            "Owner Earnings / Last Close Price"
        ]
        self.assertAlmostEqual(number(expected), (200.0 / 10.0) / 50.0)

        def facts(ticker: str):
            table = {
                "CHEAP": ( [2024], {2024: _stmt(oe=400.0, shares=10.0)}, "1", "Cheap Co" ),
                "MID": ( [2024], {2024: _stmt(oe=200.0, shares=10.0)}, "2", "Mid Co" ),
                "RICH": ( [2023], {2023: _stmt(oe=50.0, shares=10.0)}, "3", "Rich Co" ),
                "SKIP": ( [2024], {2024: _stmt(oe=100.0, shares=10.0)}, "4", "Skip Co" ),
            }
            return table[ticker]

        def quote(ticker: str):
            if ticker == "SKIP":
                return None
            prices = {"CHEAP": 100.0, "MID": 100.0, "RICH": 100.0}
            return {"price": prices[ticker], "as_of": "2026-09-16"}

        payload = build_payload(
            ["RICH", "CHEAP", "SKIP", "MID"],
            fetch_facts=facts,
            fetch_quote=quote,
            built_at="2026-09-17T02:00:00+00:00",
        )
        tickers = [r["ticker"] for r in payload["rows"]]
        self.assertEqual(tickers, ["CHEAP", "MID", "RICH"])
        self.assertEqual(payload["count"], 3)
        self.assertEqual(payload["skipped"], 1)
        self.assertEqual(payload["universe"], "sp500")
        # Legacy fixtures omit debt_state; 20.0 debt defaults to positive.
        self.assertEqual(payload["rows"][0]["debt"], 20.0)
        self.assertEqual(payload["rows"][0]["debt_state"], "positive")
        self.assertEqual(
            payload["meta"]["debt_coverage"],
            {
                "zero": 0,
                "positive": 3,
                "unknown": 0,
                "n/a": 0,
                "unknown_tickers": [],
            },
        )
        cheap = payload["rows"][0]
        self.assertEqual(cheap["ticker"], "CHEAP")
        self.assertAlmostEqual(cheap["oe_per_share"], 40.0)
        self.assertAlmostEqual(cheap["oe_yield"], 0.4)
        self.assertEqual(cheap["fy"], 2024)
        self.assertEqual(cheap["price_as_of"], "2026-09-16")
        self.assertEqual(payload["price_as_of"], "2026-09-16")
        for key in (
            "ticker",
            "name",
            "oe_yield",
            "oe_per_share",
            "price",
            "fy",
            "price_as_of",
        ):
            self.assertIn(key, cheap)

    def test_debt_coverage_counts_and_unknown_tickers(self):
        def facts(ticker: str):
            by_ticker = {
                "ZERO": (_stmt(oe=100.0, shares=10.0) | {"debt": 0.0, "debt_state": "zero"}),
                "LEV": (_stmt(oe=300.0, shares=10.0) | {"debt": 50.0, "debt_state": "positive"}),
                "NONE": (_stmt(oe=200.0, shares=10.0) | {"debt": None}),
                "OLDZERO": (_stmt(oe=50.0, shares=10.0) | {"debt": 0.0}),
            }
            stmt = by_ticker[ticker]
            return ([2024], {2024: stmt}, "1", ticker)

        def quote(_ticker: str):
            return {"price": 100.0, "as_of": "2026-09-16"}

        payload = build_payload(
            ["NONE", "LEV", "ZERO", "OLDZERO"],
            fetch_facts=facts,
            fetch_quote=quote,
            built_at="2026-09-17T02:00:00+00:00",
        )
        by_ticker = {row["ticker"]: row for row in payload["rows"]}
        self.assertEqual(by_ticker["ZERO"]["debt"], 0.0)
        self.assertEqual(by_ticker["ZERO"]["debt_state"], "zero")
        self.assertEqual(by_ticker["LEV"]["debt_state"], "positive")
        self.assertIsNone(by_ticker["NONE"]["debt"])
        self.assertEqual(by_ticker["NONE"]["debt_state"], "unknown")
        self.assertEqual(by_ticker["OLDZERO"]["debt_state"], "zero")
        self.assertEqual(
            payload["meta"]["debt_coverage"],
            {
                "zero": 2,
                "positive": 1,
                "unknown": 1,
                "n/a": 0,
                "unknown_tickers": ["NONE"],
            },
        )

    def test_financials_sector_is_debt_na(self):
        def facts(ticker: str):
            stmt = _stmt(oe=100.0, shares=10.0) | {
                "debt": 40.0,
                "debt_state": "positive",
            }
            return [2024], {2024: stmt}, "1", ticker

        def quote(_ticker: str):
            return {"price": 100.0, "as_of": "2026-09-16"}

        payload = build_payload(
            ["JPM", "AAPL", "ORPHAN"],
            fetch_facts=facts,
            fetch_quote=quote,
            built_at="2026-09-17T02:00:00+00:00",
            sectors={"JPM": "Financials", "AAPL": "Information Technology"},
        )
        by_ticker = {row["ticker"]: row for row in payload["rows"]}
        self.assertEqual(by_ticker["JPM"]["debt"], 40.0)
        self.assertEqual(by_ticker["JPM"]["debt_state"], "n/a")
        self.assertEqual(by_ticker["AAPL"]["debt_state"], "positive")
        # Missing from the sectors map stays non-financial.
        self.assertEqual(by_ticker["ORPHAN"]["debt_state"], "positive")
        self.assertEqual(payload["meta"]["debt_coverage"]["n/a"], 1)
        self.assertEqual(payload["meta"]["debt_coverage"]["positive"], 2)

    def test_skips_pathological_yield(self):
        def facts(ticker: str):
            return [2024], {2024: _stmt(oe=400.0, shares=10.0)}, "1", "Bad Co"

        def quote(ticker: str):
            return {"price": 10.0, "as_of": "2026-09-16"}  # yield 4.0 → blank OE

        payload = build_payload(
            ["BAD"],
            fetch_facts=facts,
            fetch_quote=quote,
            built_at="2026-09-17T02:00:00+00:00",
        )
        self.assertEqual(payload["count"], 1)
        self.assertEqual(payload["ranked"], 0)
        self.assertEqual(payload["skipped"], 0)
        row = payload["rows"][0]
        self.assertIsNone(row["oe_yield"])
        self.assertIsNone(row["payback_years"])
        self.assertIn("scale", row["oe_note"])

    def test_financial_net_income_basis_keeps_yield_window(self):
        self.assertTrue(is_financial_company("JPM"))
        self.assertTrue(is_financial_company("NOTINSP500", sic=6021))
        self.assertTrue(is_financial_company("NOTINSP500", sic=6799))
        self.assertFalse(is_financial_company("NOTINSP500", sic=6798))
        self.assertFalse(is_financial_company("NOTINSP500", sic=5812))
        self.assertFalse(is_financial_company("AAPL"))
        self.assertFalse(is_financial_company("AAPL", sic=6021))

        def facts(ticker: str):
            if ticker == "NONI":
                missing = _stmt(oe=0.0, shares=10.0) | {"net_income": None, "owner_earnings": None}
                return [2024], {2024: missing}, "2", "No NI Bank"
            # JPM: latest yield 10%, two-year mean 25% → conservative "latest".
            # AAPL: latest yield 40%, two-year mean 25% → conservative "2y avg".
            if ticker == "AAPL":
                latest = _stmt(oe=400.0, shares=10.0) | {"net_income": 400.0}
                prior = _stmt(oe=100.0, shares=10.0) | {"net_income": 100.0}
                return [2024, 2023], {2024: latest, 2023: prior}, "3", "Apple"
            latest = _stmt(oe=100.0, shares=10.0) | {"net_income": 100.0}
            prior = _stmt(oe=400.0, shares=10.0) | {"net_income": 400.0}
            return [2024, 2023], {2024: latest, 2023: prior}, "1", "JPMorgan"

        def quote(_ticker: str):
            return {"price": 100.0, "as_of": "2026-09-16"}

        payload = build_payload(
            ["JPM", "NONI", "AAPL"],
            fetch_facts=facts,
            fetch_quote=quote,
            built_at="2026-09-17T02:00:00+00:00",
            sectors={"JPM": "Financials", "NONI": "Financials", "AAPL": "Information Technology"},
        )
        by_ticker = {row["ticker"]: row for row in payload["rows"]}
        jpm = by_ticker["JPM"]
        self.assertEqual(jpm["oe_basis_note"], OE_BASIS_FINANCIAL)
        self.assertEqual(jpm["oe_yield_basis"], "latest")
        self.assertAlmostEqual(jpm["oe_yield_cons"], 0.10)
        self.assertAlmostEqual(jpm["oe_yield"], 0.25)
        self.assertIsNone(jpm["oe_note"])
        self.assertIsNone(by_ticker["AAPL"]["oe_basis_note"])
        self.assertEqual(by_ticker["AAPL"]["oe_yield_basis"], "2y avg")
        noni = by_ticker["NONI"]
        self.assertIsNone(noni["oe_yield"])
        self.assertEqual(noni["oe_note"], OE_NOTE_NO_NI)
        self.assertEqual(noni["oe_basis_note"], OE_BASIS_FINANCIAL)
        self.assertEqual(payload["count"], 3)
        self.assertEqual(payload["ranked"] + sum(1 for r in payload["rows"] if r["oe_yield"] is None), payload["count"])

    def test_non_sp_financial_sic_sets_basis_note(self):
        def facts(_ticker: str):
            latest = _stmt(oe=50.0, shares=10.0) | {"net_income": 50.0}
            prior = _stmt(oe=200.0, shares=10.0) | {"net_income": 200.0}
            return [2024, 2023], {2024: latest, 2023: prior}, "1", "Regional Bank"

        def quote(_ticker: str):
            return {"price": 25.0, "as_of": "2026-09-16"}

        with patch("app.classification.is_financial_company", return_value=True):
            payload = build_payload(
                ["REGNAL"],
                fetch_facts=facts,
                fetch_quote=quote,
                built_at="2026-09-17T02:00:00+00:00",
                sectors={},
            )
        row = payload["rows"][0]
        self.assertEqual(row["oe_basis_note"], OE_BASIS_FINANCIAL)
        self.assertEqual(row["oe_yield_basis"], "latest")
        self.assertAlmostEqual(row["oe_yield_cons"], 0.2)

    def test_rank_rows_high_to_low(self):
        ranked = rank_rows(
            [
                {"ticker": "B", "oe_yield": 0.1},
                {"ticker": "A", "oe_yield": 0.5},
                {"ticker": "C", "oe_yield": None},
            ]
        )
        self.assertEqual([r["ticker"] for r in ranked], ["A", "B", "C"])

    def test_fail_soft_keeps_previous_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "sp500-oe-yield.json"
            prior = {
                "universe": "sp500",
                "count": 1,
                "rows": [
                    {
                        "ticker": "AAPL",
                        "name": "Apple Inc.",
                        "oe_yield": 0.04,
                        "oe_per_share": 6.0,
                        "price": 150.0,
                        "fy": 2024,
                        "price_as_of": "2026-09-16",
                    }
                ],
                "built_at": "2026-09-16T22:00:00+00:00",
                "stale": False,
                "error": None,
            }
            cache.write_text(json.dumps(prior), encoding="utf-8")

            def boom(_ticker: str):
                raise RuntimeError("network down")

            with (
                patch("app.screen.CACHE_PATH", cache),
                patch("app.screen.CACHE_DIR", Path(tmp)),
                patch("app.screen.BACKEND_SEED_PATH", Path(tmp) / "missing-seed.json"),
                patch("app.screen.PUBLIC_SEED_PATH", Path(tmp) / "missing-public.json"),
            ):
                kept = screen_build(
                    ["AAPL"],
                    fail_soft=True,
                    fetch_facts=boom,
                    fetch_quote=lambda _t: {"price": 1.0, "as_of": "2026-09-16"},
                )
            self.assertTrue(kept["stale"])
            self.assertEqual(kept["rows"][0]["ticker"], "AAPL")
            self.assertIn("rebuild failed", kept["error"])


class ScreenApiTests(unittest.TestCase):
    def test_get_serves_seed_shape(self):
        client = TestClient(app)
        response = client.get("/screen/sp500-oe-yield")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["universe"], "sp500")
        self.assertIsInstance(body["rows"], list)
        self.assertGreaterEqual(len(body["rows"]), 1)
        self.assertIn("built_at", body)
        row0 = body["rows"][0]
        for key in ("ticker", "oe_yield", "oe_per_share", "price", "fy"):
            self.assertIn(key, row0)

    def test_rebuild_requires_token(self):
        client = TestClient(app)
        response = client.post("/screen/sp500-oe-yield/rebuild")
        self.assertEqual(response.status_code, 403)

    def test_rebuild_with_token_uses_fail_soft(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "sp500-oe-yield.json"
            write_snapshot_payload = {
                "universe": "sp500",
                "count": 1,
                "skipped": 0,
                "built_at": "2026-09-16T22:00:00+00:00",
                "price_as_of": "2026-09-16",
                "stale": False,
                "error": None,
                "rows": [
                    {
                        "ticker": "AAPL",
                        "name": "Apple Inc.",
                        "oe_yield": 0.04,
                        "oe_per_share": 6.0,
                        "price": 150.0,
                        "fy": 2024,
                        "price_as_of": "2026-09-16",
                    }
                ],
            }
            with (
                patch("app.screen.CACHE_PATH", cache),
                patch("app.screen.CACHE_DIR", Path(tmp)),
                patch("app.screen.BACKEND_SEED_PATH", Path(tmp) / "seed.json"),
                patch("app.screen.PUBLIC_SEED_PATH", Path(tmp) / "public.json"),
                patch.dict(os.environ, {"SCREEN_REBUILD_TOKEN": "secret"}, clear=False),
            ):
                write_snapshot(write_snapshot_payload)

                def boom(_t: str):
                    raise RuntimeError("no net")

                with (
                    patch("app.screen._live_facts", boom),
                    patch("app.screen._live_quote", lambda _t: None),
                ):
                    client = TestClient(app)
                    response = client.post(
                        "/screen/sp500-oe-yield/rebuild",
                        headers={"Authorization": "Bearer secret"},
                    )
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.json().get("stale"))




class TestSectorColumns(unittest.TestCase):
    def test_columns_and_coverage(self):
        from app.screen import column_coverage, sector_columns

        cols = sector_columns(
            {2024: {"equity": 200.0, "net_income": 50.0, "revenue": 100.0, "debt": 100.0}},
            years=[2024], price=100.0, oe_per_share=5.0, debt_state="positive",
        )
        self.assertEqual(cols["payback_years"], 20.0)
        self.assertEqual(cols["ni_margin"], 0.5)
        self.assertEqual(cols["debt_to_equity"], 0.5)
        self.assertIs(cols["no_debt"], False)
        self.assertEqual(cols["years"], 1)
        neg = sector_columns(
            {2024: {"equity": -10.0, "net_income": 5.0, "revenue": 20.0}},
            years=[2024], price=100.0, oe_per_share=-1.0, debt_state="unknown",
        )
        self.assertIsNone(neg["payback_years"])
        self.assertEqual(neg["ni_margin"], 0.25)
        self.assertIsNone(neg["debt_to_equity"])
        self.assertIsNone(neg["no_debt"])
        self.assertEqual(neg["years"], 1)
        zero = sector_columns(
            {2024: {"equity": 10.0, "net_income": 1.0, "revenue": 10.0, "debt": 0.0}},
            years=[2024], price=10.0, oe_per_share=1.0, debt_state="zero",
        )
        self.assertTrue(zero["no_debt"])
        self.assertEqual(zero["debt_to_equity"], 0.0)
        cov = column_coverage([cols, neg])
        self.assertEqual(cov["payback_years"], {"known": 1, "unknown": 1})
        self.assertEqual(cov["no_debt"], {"known": 1, "unknown": 1})


class ScreenCoverageTests(unittest.TestCase):
    """#52: every S&P map ticker gets a row or an explicit exclusion reason."""

    def test_bank_without_oe_is_a_row_with_blanks(self):
        stmt: StatementRow = {
            "net_income": 57048e6, "equity": 362438e6, "shares": 2781.5e6,
            "revenue": 182447e6, "debt": 400e9, "owner_earnings": None,
        }
        multi: StatementRow = {**stmt, "owner_earnings": 5e9, "shares": None}

        payload = build_payload(
            ["JPM", "MULTI", "NEW", "NOQ"],
            fetch_facts=lambda t: {
                "JPM": ([2025], {2025: stmt}, "19617", "JPMorgan Chase & Co"),
                "MULTI": ([2025], {2025: multi}, "1", "Multi"),
                "NEW": ([], {}, "2", "New"),
                "NOQ": ([2025], {2025: stmt}, "3", "NoQuote"),
            }[t],
            fetch_quote=lambda t: None if t == "NOQ" else {"price": 331.43, "as_of": "2026-10-14"},
            sectors={"JPM": "Financials"},
            built_at="2026-10-14T22:00:00+00:00",
        )
        rows = {r["ticker"]: r for r in payload["rows"]}
        jpm = rows["JPM"]
        self.assertIsNone(jpm["oe_yield"])
        self.assertIsNone(jpm["payback_years"])
        self.assertAlmostEqual(jpm["ni_margin"], 57048 / 182447)
        self.assertEqual(jpm["years"], 1)
        self.assertNotIn("ni_to_equity", jpm)
        self.assertEqual(jpm["debt_state"], "n/a")
        self.assertIn("no owner earnings", jpm["oe_note"])
        self.assertIn("no share count", rows["MULTI"]["oe_note"])
        self.assertEqual(
            {e["ticker"]: e["reason"] for e in payload["excluded"]},
            {"NEW": screen.EXCLUDE_NO_FACTS, "NOQ": screen.EXCLUDE_NO_PRICE},
        )
        self.assertEqual(payload["count"] + payload["skipped"], 4)

    def test_snapshot_covers_every_map_ticker(self):
        snap = json.loads(screen.BACKEND_SEED_PATH.read_text(encoding="utf-8"))
        if "excluded" not in snap:
            self.skipTest("snapshot predates #52 exclusion reasons")
        have = {r["ticker"] for r in snap["rows"]} | {e["ticker"] for e in snap["excluded"]}
        self.assertEqual(set(load_universe()) - have, set())
        for e in snap["excluded"]:
            self.assertTrue(e.get("reason"), e)

    def test_snapshot_jpm_row_golden(self):
        snap = json.loads(screen.BACKEND_SEED_PATH.read_text(encoding="utf-8"))
        if "excluded" not in snap:
            self.skipTest("snapshot predates #52 exclusion reasons")
        jpm = next(r for r in snap["rows"] if r["ticker"] == "JPM")
        self.assertEqual(jpm["sector"], "Financials")
        self.assertEqual(jpm["sub_industry"], "Diversified Banks")
        self.assertGreaterEqual(jpm["fy"], 2025)
        if "ni_margin" in jpm:  # #58: up-to-5y NI / revenue margin
            self.assertGreater(jpm["ni_margin"], 0.15)
            self.assertLess(jpm["ni_margin"], 0.50)
        else:  # seed predates #58
            self.assertGreater(jpm["ni_to_equity"], 0.10)
            self.assertLess(jpm["ni_to_equity"], 0.25)


class TestStaleSchedule(unittest.TestCase):
    def _served_stale(self, built_at: str, now: datetime) -> bool:
        class FrozenDatetime(datetime):
            @classmethod
            def now(cls, tz=None):
                return now if tz is None else now.astimezone(tz)

        payload = {
            "universe": "sp500",
            "count": 0,
            "skipped": 0,
            "built_at": built_at,
            "price_as_of": "2026-11-20",
            "stale": False,
            "error": None,
            "rows": [],
        }
        with patch("app.screen.datetime", FrozenDatetime):
            return bool(screen._serve(payload)["stale"])

    def test_friday_build_fresh_on_saturday_and_sunday(self):
        friday_build = "2026-11-20T22:00:00+00:00"
        self.assertFalse(
            self._served_stale(friday_build, datetime(2026, 11, 21, 12, 0, tzinfo=UTC))
        )
        self.assertFalse(
            self._served_stale(friday_build, datetime(2026, 11, 22, 12, 0, tzinfo=UTC))
        )

    def test_friday_build_stale_on_tuesday_1200_utc(self):
        friday_build = "2026-11-20T22:00:00+00:00"
        self.assertTrue(
            self._served_stale(friday_build, datetime(2026, 11, 24, 12, 0, tzinfo=UTC))
        )

    def test_wednesday_build_fresh_on_thursday_1200_utc(self):
        wednesday_build = "2026-11-18T22:00:00+00:00"
        self.assertFalse(
            self._served_stale(wednesday_build, datetime(2026, 11, 19, 12, 0, tzinfo=UTC))
        )

    def test_monday_grace_period_boundary(self):
        friday_build = "2026-11-20T22:00:00+00:00"
        self.assertFalse(
            self._served_stale(friday_build, datetime(2026, 11, 23, 23, 0, tzinfo=UTC))
        )
        self.assertFalse(
            self._served_stale(friday_build, datetime(2026, 11, 24, 9, 59, tzinfo=UTC))
        )
        self.assertTrue(
            self._served_stale(friday_build, datetime(2026, 11, 24, 10, 1, tzinfo=UTC))
        )


class Sp1500ScreenTests(unittest.TestCase):
    def test_universe_for_slug_and_load_universe_tiers(self):
        self.assertEqual(universe_for_slug("sp500-oe-yield"), "sp500")
        self.assertEqual(universe_for_slug("sp1500-oe-yield"), "sp1500")
        with self.assertRaises(ValueError):
            universe_for_slug("sp400-oe-yield")

        sp1500 = load_universe(universe="sp1500")
        self.assertGreaterEqual(len(sp1500), 1400)
        self.assertIn("AAPL", sp1500)
        self.assertIn("COLM", sp1500)
        self.assertIn("UAA", sp1500)

    def test_with_gics_stamps_index_sic_with_dot_hyphen_normalization_and_excluded(self):
        payload: dict[str, Any] = {
            "rows": [
                {"ticker": "BRK.B", "oe_yield": 0.05},
                {"ticker": "COLM", "oe_yield": 0.08},
            ],
            "excluded": [{"ticker": "UAA", "reason": "no quote"}],
        }
        with_gics(payload)
        by_t = {r["ticker"]: r for r in payload["rows"]}
        self.assertEqual(by_t["BRK.B"]["index"], "sp500")
        self.assertEqual(by_t["BRK.B"]["sector"], "Financials")
        self.assertEqual(by_t["BRK.B"]["sic"], 6331)
        self.assertEqual(by_t["COLM"]["index"], "sp400")
        self.assertEqual(by_t["COLM"]["sic"], 2300)
        self.assertEqual(payload["excluded"][0]["index"], "sp600")

    def test_slice_payload_filters_reranks_and_recomputes_metadata(self):
        raw: dict[str, Any] = {
            "universe": "sp1500",
            "built_at": "2026-11-23T22:00:00+00:00",
            "stale": False,
            "error": None,
            "caveat": "test",
            "rows": [
                {
                    "ticker": "COLM",
                    "index": "sp400",
                    "oe_yield": 0.12,
                    "price_as_of": "2026-11-23",
                    "debt_state": "zero",
                    "payback_years": 8.0,
                    "ni_margin": 0.1,
                    "debt_to_equity": 0.0,
                    "no_debt": True,
                },
                {
                    "ticker": "AAPL",
                    "oe_yield": 0.04,
                    "price_as_of": "2026-11-22",
                    "debt_state": "positive",
                    "payback_years": 25.0,
                    "ni_margin": 0.25,
                    "debt_to_equity": 1.5,
                    "no_debt": False,
                },
                {
                    "ticker": "JPM",
                    "index": "sp500",
                    "oe_yield": None,
                    "price_as_of": "2026-11-21",
                    "debt_state": "n/a",
                    "payback_years": None,
                    "ni_margin": 0.3,
                    "debt_to_equity": None,
                    "no_debt": None,
                },
            ],
            "excluded": [
                {"ticker": "UAA", "index": "sp600", "reason": "no facts"},
                {"ticker": "HONA", "reason": "no facts"},
            ],
        }
        sliced = slice_payload(raw, "sp500")
        self.assertEqual(raw["universe"], "sp1500")
        self.assertEqual(len(raw["rows"]), 3)
        self.assertEqual(sliced["universe"], "sp500")
        self.assertEqual([r["ticker"] for r in sliced["rows"]], ["AAPL", "JPM"])
        self.assertEqual(sliced["rows"][0]["index"], "sp500")
        self.assertEqual(sliced["count"], 2)
        self.assertEqual(sliced["ranked"], 1)
        self.assertEqual(sliced["skipped"], 1)
        self.assertEqual([e["ticker"] for e in sliced["excluded"]], ["HONA"])
        self.assertEqual(sliced["excluded"][0]["index"], "sp500")
        self.assertEqual(sliced["price_as_of"], "2026-11-22")
        self.assertEqual(sliced["meta"]["debt_coverage"]["positive"], 1)
        self.assertEqual(sliced["meta"]["debt_coverage"]["n/a"], 1)
        self.assertEqual(sliced["meta"]["debt_coverage"]["zero"], 0)
        self.assertEqual(sliced["meta"]["column_coverage"]["payback_years"], {"known": 1, "unknown": 1})

    def test_build_payload_parallel_workers_preserves_fail_soft(self):
        def facts(ticker: str):
            if ticker == "BOOM":
                raise RuntimeError("sec error")
            oe = 300.0 if ticker == "COLM" else 100.0
            return [2024], {2024: _stmt(oe=oe, shares=10.0)}, "1", f"{ticker} Co"

        payload = build_payload(
            ["AAPL", "BOOM", "COLM"],
            fetch_facts=facts,
            fetch_quote=lambda _t: {"price": 100.0, "as_of": "2026-11-23"},
            built_at="2026-11-23T22:00:00+00:00",
            universe="sp1500",
            max_workers=4,
        )
        self.assertEqual(payload["universe"], "sp1500")
        self.assertEqual([r["ticker"] for r in payload["rows"]], ["COLM", "AAPL"])
        self.assertEqual([e["ticker"] for e in payload["excluded"]], ["BOOM"])
        self.assertEqual(payload["excluded"][0]["ticker"], "BOOM")

    def test_full_sp1500_screen_build_writes_both_snapshots_and_clears_caches(self):
        def facts(ticker: str):
            oe = 200.0 if ticker == "AAPL" else 300.0
            return [2024], {2024: _stmt(oe=oe, shares=10.0)}, "1", f"{ticker} Co"

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            cache_dir = tmp_dir / "cache"
            cache_500 = cache_dir / "sp500-oe-yield.json"
            seed_500 = tmp_dir / "data" / "sp500-oe-yield.json"
            pub_500 = tmp_dir / "public" / "sp500-oe-yield.json"

            with (
                patch("app.screen.CACHE_DIR", cache_dir),
                patch("app.screen.CACHE_PATH", cache_500),
                patch("app.screen.BACKEND_SEED_PATH", seed_500),
                patch("app.screen.PUBLIC_SEED_PATH", pub_500),
                patch("app.screen.load_universe", return_value=["AAPL", "COLM", "UAA"]),
                patch("app.edgar.clear_mem_cache") as clear_edgar,
                patch("app.quote.clear_mem_cache") as clear_quote,
            ):
                built = screen_build(
                    universe="sp1500",
                    also_seed=True,
                    fetch_facts=facts,
                    fetch_quote=lambda _t: {"price": 100.0, "as_of": "2026-11-23"},
                    max_workers=2,
                )
            clear_edgar.assert_called_once()
            clear_quote.assert_called_once()
            self.assertEqual(built["universe"], "sp1500")
            self.assertEqual(built["count"], 3)
            for path in (
                cache_dir / "sp1500-oe-yield.json",
                tmp_dir / "data" / "sp1500-oe-yield.json",
                tmp_dir / "public" / "sp1500-oe-yield.json",
            ):
                self.assertTrue(path.is_file())
                self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["count"], 3)
            for path in (cache_500, seed_500, pub_500):
                self.assertTrue(path.is_file())
                sp500 = json.loads(path.read_text(encoding="utf-8"))
                self.assertEqual(sp500["universe"], "sp500")
                self.assertEqual([r["ticker"] for r in sp500["rows"]], ["AAPL"])

    def test_api_routes_and_cli_flags(self):
        client = TestClient(app)
        self.assertEqual(client.get("/screen/unknown-screen").status_code, 404)
        self.assertEqual(client.post("/screen/unknown-screen/rebuild").status_code, 404)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            cache_dir = tmp_dir / "cache"
            with (
                patch("app.screen.CACHE_DIR", cache_dir),
                patch("app.screen.CACHE_PATH", cache_dir / "sp500-oe-yield.json"),
                patch("app.screen.BACKEND_SEED_PATH", tmp_dir / "data" / "sp500-oe-yield.json"),
                patch("app.screen.PUBLIC_SEED_PATH", tmp_dir / "public" / "sp500-oe-yield.json"),
            ):
                self.assertEqual(client.get("/screen/sp1500-oe-yield").status_code, 503)
                write_snapshot(
                    {
                        "universe": "sp1500",
                        "count": 1,
                        "skipped": 0,
                        "built_at": "2026-11-23T22:00:00+00:00",
                        "stale": False,
                        "error": None,
                        "rows": [{"ticker": "COLM", "oe_yield": 0.1}],
                    },
                    universe="sp1500",
                )
                resp = client.get("/screen/sp1500-oe-yield")
                self.assertEqual(resp.status_code, 200)
                self.assertEqual(resp.json()["universe"], "sp1500")
                self.assertEqual(resp.json()["rows"][0]["index"], "sp400")

                with (
                    patch.dict(os.environ, {"SCREEN_REBUILD_TOKEN": "secret"}, clear=False),
                    patch("app.screen._live_facts", side_effect=RuntimeError("offline")),
                    patch("app.screen._live_quote", return_value=None),
                ):
                    rebuilt = client.post(
                        "/screen/sp1500-oe-yield/rebuild",
                        headers={"Authorization": "Bearer secret"},
                    )
                self.assertEqual(rebuilt.status_code, 200)
                self.assertTrue(rebuilt.json()["stale"])

        with patch(
            "app.cli.screen_build",
            return_value={"universe": "sp1500", "count": 1, "rows": [{"ticker": "COLM"}]},
        ) as mock_build:
            exit_code = cli.main(
                ["screen-build", "--universe", "sp1500", "--tickers", "COLM", "--workers", "4"]
            )
        self.assertEqual(exit_code, 0)
        mock_build.assert_called_once_with(
            ["COLM"],
            universe="sp1500",
            fail_soft=True,
            also_seed=False,
            max_workers=4,
        )

    def test_edgar_ticker_map_thread_safe_and_clear_mem_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache_file = Path(tmp) / "company_tickers.json"
            calls = 0

            def fake_get(_url: str):
                nonlocal calls
                calls += 1
                return {"0": {"ticker": "AAPL", "cik_str": 320193}}

            with (
                patch("app.edgar._TICKERS_CACHE", cache_file),
                patch("app.edgar._http_get_json", side_effect=fake_get),
            ):
                results: list[dict[str, str]] = []
                lock = threading.Lock()

                def worker():
                    got = edgar._load_ticker_map()
                    with lock:
                        results.append(got)

                threads = [threading.Thread(target=worker) for _ in range(4)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()

            self.assertEqual(calls, 1)
            self.assertEqual(len(results), 4)
            self.assertTrue(all(r == {"AAPL": "320193"} for r in results))
            self.assertFalse(cache_file.with_suffix(".tmp").exists())

        self.assertTrue(edgar._mem_cache.put("0000320193", {"entityName": "Apple"}, now=1.0))
        quote._mem["AAPL"] = (1.0, {"price": 100.0})
        edgar.clear_mem_cache()
        quote.clear_mem_cache()
        self.assertEqual(len(edgar._mem_cache), 0)
        self.assertEqual(edgar._mem_cache.total_bytes, 0)
        self.assertEqual(len(quote._mem), 0)

    def test_with_gics_stamps_sic_names_from_sic_peers(self):
        payload = {
            "universe": "sp1500",
            "rows": [
                {"ticker": "AAPL", "oe_yield": 0.05, "price_as_of": "2026-11-23"},
                {"ticker": "COLM", "oe_yield": 0.08, "price_as_of": "2026-11-23"},
            ],
            "excluded": [],
        }
        stamped = with_gics(payload)
        self.assertEqual(stamped["sic_names"]["3571"], "Electronic Computers")
        colm_sic = str(stamped["rows"][1]["sic"])
        self.assertIn(colm_sic, stamped["sic_names"])

        sliced = slice_payload(stamped, "sp500")
        self.assertEqual([r["ticker"] for r in sliced["rows"]], ["AAPL"])
        self.assertEqual(sliced["sic_names"], {"3571": "Electronic Computers"})
        self.assertNotIn(colm_sic, sliced["sic_names"])

    def test_build_payload_includes_sic_names(self):
        payload = build_payload(
            ["AAPL"],
            fetch_facts=lambda ticker: ([2024], {2024: _stmt(oe=100.0, shares=10.0)}, "1", f"{ticker} Co"),
            fetch_quote=lambda _t: {"price": 100.0, "as_of": "2026-11-23"},
            built_at="2026-11-23T22:00:00+00:00",
            universe="sp1500",
        )
        self.assertEqual(payload["sic_names"]["3571"], "Electronic Computers")


if __name__ == "__main__":
    unittest.main()
