"""Golden / mapping tests for SEC companyfacts → statements."""

from __future__ import annotations

import json
import unittest
from pathlib import Path
from unittest import mock

from app.edgar import (
    MAX_DIVIDEND_TO_DPS_SHARES_RATIO,
    _dividends_per_share_aligned,
    _http_get_json,
    _is_annual,
    _series_for_tags,
    entity_name,
    map_companyfacts_to_statements,
    rescale_share_facts,
    split_adjusted_shares,
)
from app.metrics import compute_year
from app.tags import TAG_PREFS
from tests.narrow import number

FIXTURES = Path(__file__).resolve().parent / "fixtures"
SNIPPET = FIXTURES / "aapl_companyfacts_snippet.json"
CPRT_SHARES = FIXTURES / "cprt_shares_companyfacts.json"
CPRT_REVENUE = FIXTURES / "cprt_revenue_companyfacts.json"
NVDA_SHARES = FIXTURES / "nvda_shares_companyfacts.json"

AAPL_BALLPARK = {
    2024: {"revenue": (380e9, 410e9), "net_income": (85e9, 105e9)},
    2023: {"revenue": (370e9, 400e9), "net_income": (90e9, 105e9)},
}
MSFT_BALLPARK = {
    2024: {"revenue": (220e9, 260e9), "net_income": (80e9, 100e9)},
    2023: {"revenue": (200e9, 230e9), "net_income": (65e9, 85e9)},
}


def _in_range(val, lo, hi) -> bool:
    return val is not None and lo <= val <= hi


class TestTagMappingSnippet(unittest.TestCase):
    def test_snippet_entity_name(self):
        payload = json.loads(SNIPPET.read_text(encoding="utf-8"))
        self.assertEqual(entity_name(payload), "Apple Inc.")
        self.assertIsNone(entity_name({}))
        self.assertIsNone(entity_name({"entityName": "  "}))

    def test_map_snippet_annual_only(self):
        payload = json.loads(SNIPPET.read_text(encoding="utf-8"))
        years, statements = map_companyfacts_to_statements(payload)
        self.assertEqual(years[:2], [2024, 2023])
        s24 = statements[2024]
        self.assertEqual(s24["revenue"], 391035000000)
        self.assertEqual(s24["net_income"], 93736000000)
        self.assertEqual(s24["equity"], 56950000000)
        self.assertEqual(s24["assets"], 364980000000)
        self.assertEqual(s24["total_liabilities"], 308030000000)
        self.assertEqual(s24["cash"], 29943000000)
        self.assertEqual(s24["dividends"], 15234000000)
        self.assertEqual(s24["owner_earnings"], 118254000000 - 9447000000)
        self.assertAlmostEqual(number(s24["shares"]), 15340883000)
        self.assertNotEqual(s24["revenue"], 85777000000)

    def test_missing_tag_is_null(self):
        payload = {
            "facts": {
                "us-gaap": {
                    "NetIncomeLoss": {
                        "units": {
                            "USD": [
                                {
                                    "end": "2024-12-31",
                                    "val": 100,
                                    "fy": 2024,
                                    "fp": "FY",
                                    "form": "10-K",
                                    "filed": "2025-01-01",
                                }
                            ]
                        }
                    }
                }
            }
        }
        years, statements = map_companyfacts_to_statements(payload)
        self.assertEqual(years, [2024])
        self.assertEqual(statements[2024]["net_income"], 100)
        self.assertIsNone(statements[2024]["revenue"])
        self.assertIsNone(statements[2024]["owner_earnings"])

    def test_map_returns_all_core_years(self):
        usd = [
            {
                "end": f"{y}-12-31",
                "val": float(y),
                "fy": y,
                "fp": "FY",
                "form": "10-K",
                "filed": f"{y + 1}-01-01",
            }
            for y in range(2015, 2025)
        ]
        payload = {
            "facts": {
                "us-gaap": {
                    "Revenues": {"units": {"USD": usd}},
                    "NetIncomeLoss": {"units": {"USD": usd}},
                }
            }
        }
        years, statements = map_companyfacts_to_statements(payload)
        self.assertEqual(years, list(range(2024, 2014, -1)))
        self.assertEqual(len(statements), 10)


class TestLiveGolden(unittest.TestCase):
    def _live_or_skip(self, ticker: str):
        from app import edgar

        cik_map = {"AAPL": "320193", "MSFT": "789019"}
        cache = edgar._cache_path(cik_map.get(ticker, "0"))
        try:
            return edgar.statements_for_ticker(ticker)
        except Exception as exc:
            if cache.is_file():
                raise
            self.skipTest(f"network/edgar unavailable for {ticker}: {exc}")

    def test_aapl_live_ballpark(self):
        years, statements, cik, company_name = self._live_or_skip("AAPL")
        self.assertTrue(cik)
        self.assertEqual(company_name, "Apple Inc.")
        self.assertGreater(len(years), 5)
        checked = 0
        for y, fields in AAPL_BALLPARK.items():
            if y not in statements:
                continue
            for field, (lo, hi) in fields.items():
                val = statements[y].get(field)
                self.assertTrue(
                    _in_range(val, lo, hi),
                    f"AAPL {y} {field}={val} not in [{lo}, {hi}]",
                )
                checked += 1
        if checked == 0:
            self.skipTest("no overlapping ballpark years in live AAPL facts")

    def test_msft_live_ballpark(self):
        years, statements, cik, _company_name = self._live_or_skip("MSFT")
        self.assertTrue(cik)
        self.assertGreater(len(years), 5)
        checked = 0
        for y, fields in MSFT_BALLPARK.items():
            if y not in statements:
                continue
            for field, (lo, hi) in fields.items():
                val = statements[y].get(field)
                self.assertTrue(
                    _in_range(val, lo, hi),
                    f"MSFT {y} {field}={val} not in [{lo}, {hi}]",
                )
                checked += 1
        if checked == 0:
            self.skipTest("no overlapping ballpark years in live MSFT facts")


class TestCompanyfacts404(unittest.TestCase):
    def test_http_404_is_unknown_ticker_not_url(self):
        class Resp:
            status_code = 404

            def raise_for_status(self):
                raise AssertionError("404 must not call raise_for_status")

            def json(self):
                raise AssertionError("404 must not parse body")

        class Client:
            def __init__(self, *args, **kwargs):
                pass

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def get(self, url):
                return Resp()

        with (
            mock.patch("app.edgar.httpx.Client", Client),
            self.assertRaises(ValueError) as ctx,
        ):
            _http_get_json("https://data.sec.gov/api/xbrl/companyfacts/CIK0000000000.json")
        self.assertIn("unknown ticker", str(ctx.exception).lower())
        self.assertNotIn("sec.gov", str(ctx.exception).lower())


def _share_entry(
    *,
    end: str,
    val: float,
    fy: int,
    filed: str,
    start: str | None = None,
    form: str = "10-K",
    fp: str = "FY",
) -> dict:
    entry: dict = {
        "end": end,
        "val": val,
        "fy": fy,
        "fp": fp,
        "form": form,
        "filed": filed,
    }
    if start is not None:
        entry["start"] = start
    return entry


def _shares_payload(entries: list[dict], *, ratio_entries: list[dict] | None = None) -> dict:
    us_gaap: dict = {
        "WeightedAverageNumberOfDilutedSharesOutstanding": {
            "units": {"shares": entries}
        }
    }
    if ratio_entries is not None:
        us_gaap["StockholdersEquityNoteStockSplitConversionRatio1"] = {
            "units": {"pure": ratio_entries}
        }
    return {"facts": {"us-gaap": us_gaap}}


class TestSplitAdjustedSharesSynthetic(unittest.TestCase):
    def test_latest_filed_restatement_wins(self):
        # Same period restated 2x in a later filing; fy pick stays on original fy.
        entries = [
            _share_entry(
                start="2021-01-01",
                end="2021-12-31",
                val=100.0,
                fy=2021,
                filed="2022-02-01",
            ),
            _share_entry(
                start="2021-01-01",
                end="2021-12-31",
                val=200.0,
                fy=2022,
                filed="2023-02-01",
            ),
            _share_entry(
                start="2022-01-01",
                end="2022-12-31",
                val=200.0,
                fy=2022,
                filed="2023-02-01",
            ),
        ]
        shares = split_adjusted_shares(_shares_payload(entries)["facts"]["us-gaap"])
        self.assertAlmostEqual(shares[2021], 200.0)
        self.assertAlmostEqual(shares[2022], 200.0)

    def test_later_thousand_fold_scale_error_does_not_win(self):
        # CPRT FY2012: 131428000 in the 2012 and 2013 10-Ks, then 131428 in the
        # 2014 10-K. The last figure is a unit scale error, not a restatement.
        entries = [
            _share_entry(
                start="2011-08-01",
                end="2012-07-31",
                val=131428000.0,
                fy=2012,
                filed="2012-10-01",
            ),
            _share_entry(
                start="2011-08-01",
                end="2012-07-31",
                val=131428000.0,
                fy=2013,
                filed="2013-09-30",
            ),
            _share_entry(
                start="2011-08-01",
                end="2012-07-31",
                val=131428.0,
                fy=2014,
                filed="2015-10-01",
            ),
        ]
        shares = split_adjusted_shares(_shares_payload(entries)["facts"]["us-gaap"])
        self.assertAlmostEqual(shares[2012], 131428000.0)

    def test_unrestated_older_year_gets_implied_factor(self):
        # FY2020 never restated; FY2021 restated 4x on a later filing → factor applies back.
        entries = [
            _share_entry(
                start="2019-01-01",
                end="2019-12-31",
                val=100.0,
                fy=2020,
                filed="2020-02-01",
            ),
            _share_entry(
                start="2019-01-01",
                end="2019-12-31",
                val=100.0,
                fy=2021,
                filed="2021-02-01",
            ),
            _share_entry(
                start="2020-01-01",
                end="2020-12-31",
                val=100.0,
                fy=2021,
                filed="2021-02-01",
            ),
            _share_entry(
                start="2020-01-01",
                end="2020-12-31",
                val=400.0,
                fy=2022,
                filed="2022-02-01",
            ),
            _share_entry(
                start="2021-01-01",
                end="2021-12-31",
                val=400.0,
                fy=2022,
                filed="2022-02-01",
            ),
        ]
        shares = split_adjusted_shares(_shares_payload(entries)["facts"]["us-gaap"])
        self.assertAlmostEqual(shares[2020], 400.0)
        self.assertAlmostEqual(shares[2021], 400.0)
        self.assertAlmostEqual(shares[2022], 400.0)

    def test_small_revision_is_not_a_split(self):
        entries = [
            _share_entry(
                start="2020-01-01",
                end="2020-12-31",
                val=100.0,
                fy=2020,
                filed="2021-02-01",
            ),
            _share_entry(
                start="2020-01-01",
                end="2020-12-31",
                val=100.0,
                fy=2021,
                filed="2022-02-01",
            ),
            _share_entry(
                start="2021-01-01",
                end="2021-12-31",
                val=100.0,
                fy=2021,
                filed="2022-02-01",
            ),
            _share_entry(
                start="2021-01-01",
                end="2021-12-31",
                val=103.0,
                fy=2022,
                filed="2023-02-01",
            ),
        ]
        shares = split_adjusted_shares(_shares_payload(entries)["facts"]["us-gaap"])
        # Latest restatement wins for 2021; r=1.03 is not a split so 2020 stays 100.
        self.assertAlmostEqual(shares[2021], 103.0)
        self.assertAlmostEqual(shares[2020], 100.0)

    def test_split_before_10k_is_not_applied_twice(self):
        # 10:1 split before the FY2025 10-K. The 10-K already restates annual
        # shares. A later 10-Q restates the prior-year quarter. Annual stays
        # on the 10-K basis (NFLX / NOW / TPL).
        entries = [
            _share_entry(
                start="2024-01-01",
                end="2024-12-31",
                val=100.0,
                fy=2024,
                filed="2025-02-01",
            ),
            _share_entry(
                start="2024-01-01",
                end="2024-12-31",
                val=1000.0,
                fy=2025,
                filed="2026-02-15",
            ),
            _share_entry(
                start="2025-01-01",
                end="2025-12-31",
                val=1000.0,
                fy=2025,
                filed="2026-02-15",
            ),
            _share_entry(
                start="2025-01-01",
                end="2025-03-31",
                val=250.0,
                fy=2025,
                filed="2025-04-20",
                form="10-Q",
                fp="Q1",
            ),
            _share_entry(
                start="2025-01-01",
                end="2025-03-31",
                val=2500.0,
                fy=2026,
                filed="2026-04-20",
                form="10-Q",
                fp="Q1",
            ),
        ]
        shares = split_adjusted_shares(_shares_payload(entries)["facts"]["us-gaap"])
        self.assertAlmostEqual(shares[2024], 1000.0)
        self.assertAlmostEqual(shares[2025], 1000.0)

    def test_split_after_10k_uses_later_10q_comparatives(self):
        # Last 10-K is pre-split. A later 10-Q restates the comparative quarter 4x
        # (BKNG / CRWD). Annual shares, filed before B, are multiplied.
        entries = [
            _share_entry(
                start="2023-01-01",
                end="2023-12-31",
                val=100.0,
                fy=2023,
                filed="2024-02-01",
            ),
            _share_entry(
                start="2023-01-01",
                end="2023-03-31",
                val=25.0,
                fy=2023,
                filed="2023-05-01",
                form="10-Q",
                fp="Q1",
            ),
            _share_entry(
                start="2023-01-01",
                end="2023-03-31",
                val=100.0,
                fy=2024,
                filed="2024-05-10",
                form="10-Q",
                fp="Q1",
            ),
        ]
        shares = split_adjusted_shares(_shares_payload(entries)["facts"]["us-gaap"])
        self.assertAlmostEqual(shares[2023], 400.0)

    def test_reverse_split_after_10k(self):
        # 1:3 reverse. Only the later 10-Q shows the restated comparative.
        entries = [
            _share_entry(
                start="2023-01-01",
                end="2023-12-31",
                val=300.0,
                fy=2023,
                filed="2024-02-01",
            ),
            _share_entry(
                start="2023-01-01",
                end="2023-03-31",
                val=90.0,
                fy=2023,
                filed="2023-05-01",
                form="10-Q",
                fp="Q1",
            ),
            _share_entry(
                start="2023-01-01",
                end="2023-03-31",
                val=30.0,
                fy=2024,
                filed="2024-05-10",
                form="10-Q",
                fp="Q1",
            ),
        ]
        shares = split_adjusted_shares(_shares_payload(entries)["facts"]["us-gaap"])
        self.assertAlmostEqual(shares[2023], 100.0)

    def test_scale_glitch_round_trip_is_ignored(self):
        # One filing reports shares ×1000, the next filing is back to normal.
        # 1000 is outside 1/60..60, so it is not a split.
        entries = [
            _share_entry(
                start="2023-01-01",
                end="2023-12-31",
                val=100.0,
                fy=2023,
                filed="2024-02-01",
            ),
            _share_entry(
                start="2023-01-01",
                end="2023-03-31",
                val=25.0,
                fy=2023,
                filed="2023-05-01",
                form="10-Q",
                fp="Q1",
            ),
            _share_entry(
                start="2023-01-01",
                end="2023-03-31",
                val=25000.0,
                fy=2024,
                filed="2024-05-10",
                form="10-Q",
                fp="Q1",
            ),
            _share_entry(
                start="2023-01-01",
                end="2023-03-31",
                val=25.0,
                fy=2024,
                filed="2024-08-01",
                form="10-Q",
                fp="Q2",
            ),
        ]
        shares = split_adjusted_shares(_shares_payload(entries)["facts"]["us-gaap"])
        self.assertAlmostEqual(shares[2023], 100.0)

    def test_small_10q_restatement_is_not_a_split(self):
        entries = [
            _share_entry(
                start="2023-01-01",
                end="2023-12-31",
                val=100.0,
                fy=2023,
                filed="2024-02-01",
            ),
            _share_entry(
                start="2023-01-01",
                end="2023-03-31",
                val=25.0,
                fy=2023,
                filed="2023-05-01",
                form="10-Q",
                fp="Q1",
            ),
            _share_entry(
                start="2023-01-01",
                end="2023-03-31",
                val=26.0,
                fy=2024,
                filed="2024-05-10",
                form="10-Q",
                fp="Q1",
            ),
        ]
        shares = split_adjusted_shares(_shares_payload(entries)["facts"]["us-gaap"])
        self.assertAlmostEqual(shares[2023], 100.0)

    def test_split_tag_without_share_count_change_is_ignored(self):
        # Ratio tag says 10x; 10-Q comparatives are unchanged, so no adjustment.
        entries = [
            _share_entry(
                start="2023-01-01",
                end="2023-12-31",
                val=100.0,
                fy=2023,
                filed="2024-02-01",
            ),
            _share_entry(
                start="2023-01-01",
                end="2023-03-31",
                val=25.0,
                fy=2023,
                filed="2023-05-01",
                form="10-Q",
                fp="Q1",
            ),
            _share_entry(
                start="2023-01-01",
                end="2023-03-31",
                val=25.0,
                fy=2024,
                filed="2024-05-10",
                form="10-Q",
                fp="Q1",
            ),
        ]
        ratio = [
            {
                "end": "2024-06-01",
                "val": 10.0,
                "fy": 2024,
                "fp": "Q2",
                "form": "10-Q",
                "filed": "2024-08-01",
            }
        ]
        shares = split_adjusted_shares(
            _shares_payload(entries, ratio_entries=ratio)["facts"]["us-gaap"]
        )
        self.assertAlmostEqual(shares[2023], 100.0)

    def test_two_10q_restatements_of_the_same_split_apply_once(self):
        # Two later 10-Qs each restate a comparative 4x. One jump, factor 4.
        entries = [
            _share_entry(
                start="2023-01-01",
                end="2023-12-31",
                val=100.0,
                fy=2023,
                filed="2024-02-01",
            ),
            _share_entry(
                start="2023-01-01",
                end="2023-03-31",
                val=25.0,
                fy=2023,
                filed="2023-05-01",
                form="10-Q",
                fp="Q1",
            ),
            _share_entry(
                start="2023-01-01",
                end="2023-03-31",
                val=100.0,
                fy=2024,
                filed="2024-05-10",
                form="10-Q",
                fp="Q1",
            ),
            _share_entry(
                start="2023-01-01",
                end="2023-03-31",
                val=100.0,
                fy=2024,
                filed="2024-08-01",
                form="10-Q",
                fp="Q2",
            ),
            _share_entry(
                start="2023-04-01",
                end="2023-06-30",
                val=25.0,
                fy=2023,
                filed="2023-08-01",
                form="10-Q",
                fp="Q2",
            ),
            _share_entry(
                start="2023-04-01",
                end="2023-06-30",
                val=100.0,
                fy=2024,
                filed="2024-08-01",
                form="10-Q",
                fp="Q2",
            ),
        ]
        shares = split_adjusted_shares(_shares_payload(entries)["facts"]["us-gaap"])
        self.assertAlmostEqual(shares[2023], 400.0)

    def test_two_splits_and_composite_annual_restatement_count_once(self):
        # CPRT-like: 2:1 then 2:1 a year apart. Each 10-Q comparative moves 2x.
        # The later 10-K restates the two-years-ago annual by 4 (both splits).
        # The 4x is the product of the two jumps, not a third split.
        entries = [
            _share_entry(
                start="2019-08-01",
                end="2020-07-31",
                val=100.0,
                fy=2020,
                filed="2020-09-15",
            ),
            _share_entry(
                start="2020-08-01",
                end="2021-07-31",
                val=100.0,
                fy=2021,
                filed="2021-09-15",
            ),
            _share_entry(
                start="2020-08-01",
                end="2021-07-31",
                val=400.0,
                fy=2023,
                filed="2023-09-28",
            ),
            _share_entry(
                start="2021-08-01",
                end="2022-07-31",
                val=100.0,
                fy=2022,
                filed="2022-09-15",
            ),
            _share_entry(
                start="2021-08-01",
                end="2022-07-31",
                val=400.0,
                fy=2023,
                filed="2023-09-28",
            ),
            _share_entry(
                start="2022-08-01",
                end="2023-07-31",
                val=400.0,
                fy=2023,
                filed="2023-09-28",
            ),
            _share_entry(
                start="2021-08-01",
                end="2021-10-31",
                val=25.0,
                fy=2022,
                filed="2021-12-01",
                form="10-Q",
                fp="Q1",
            ),
            _share_entry(
                start="2021-08-01",
                end="2021-10-31",
                val=50.0,
                fy=2023,
                filed="2022-12-01",
                form="10-Q",
                fp="Q1",
            ),
            _share_entry(
                start="2022-08-01",
                end="2022-10-31",
                val=50.0,
                fy=2023,
                filed="2022-12-01",
                form="10-Q",
                fp="Q1",
            ),
            _share_entry(
                start="2022-08-01",
                end="2022-10-31",
                val=100.0,
                fy=2024,
                filed="2023-12-01",
                form="10-Q",
                fp="Q1",
            ),
        ]
        shares = split_adjusted_shares(_shares_payload(entries)["facts"]["us-gaap"])
        self.assertAlmostEqual(shares[2020], 400.0)
        self.assertAlmostEqual(shares[2021], 400.0)
        self.assertAlmostEqual(shares[2022], 400.0)
        self.assertAlmostEqual(shares[2023], 400.0)


class TestSplitAdjustedSharesFixtures(unittest.TestCase):
    def test_cprt_shares_stay_near_one_billion(self):
        payload = json.loads(CPRT_SHARES.read_text(encoding="utf-8"))
        _years, statements = map_companyfacts_to_statements(payload)
        seen = [year for year in range(2013, 2027) if statements.get(year, {}).get("shares")]
        self.assertGreaterEqual(len(seen), 10)
        for year in seen:
            shares = number(statements[year]["shares"], year)
            self.assertGreaterEqual(shares, 0.90e9, msg=year)
            self.assertLessEqual(shares, 1.10e9, msg=year)

    def test_nvda_shares_stay_in_post_split_band(self):
        payload = json.loads(NVDA_SHARES.read_text(encoding="utf-8"))
        _years, statements = map_companyfacts_to_statements(payload)
        seen = [year for year in range(2010, 2027) if statements.get(year, {}).get("shares")]
        self.assertGreaterEqual(len(seen), 10)
        for year in seen:
            shares = number(statements[year]["shares"], year)
            self.assertGreaterEqual(shares, 21e9, msg=year)
            self.assertLessEqual(shares, 27e9, msg=year)


class TestIsAnnualDuration(unittest.TestCase):
    def test_duration_window_and_instant(self):
        base = {"fp": "FY", "form": "10-K", "fy": 2020, "val": 1.0}
        self.assertTrue(
            _is_annual({**base, "start": "2019-08-01", "end": "2020-07-30"})
        )  # 364 days
        self.assertTrue(
            _is_annual({**base, "start": "2019-08-01", "end": "2020-08-06"})
        )  # 371 days
        self.assertFalse(
            _is_annual({**base, "start": "2020-05-01", "end": "2020-07-31"})
        )  # 91 days
        self.assertFalse(
            _is_annual({**base, "start": "2020-02-01", "end": "2020-07-31"})
        )  # 181 days
        self.assertTrue(_is_annual({**base, "end": "2020-07-31"}))  # instant
        self.assertFalse(
            _is_annual({**base, "start": "not-a-date", "end": "2020-07-31"})
        )

    def test_quarterly_fy_falls_through_ladder(self):
        """Earlier tag with only 91-day fp=FY rows yields to a later annual tag."""
        us_gaap = {
            "Revenues": {
                "units": {
                    "USD": [
                        {
                            "start": "2019-05-01",
                            "end": "2019-07-31",
                            "val": 500_000_000,
                            "fy": 2019,
                            "fp": "FY",
                            "form": "10-K",
                            "filed": "2019-09-30",
                        }
                    ]
                }
            },
            "RevenueFromContractWithCustomerIncludingAssessedTax": {
                "units": {
                    "USD": [
                        {
                            "start": "2018-08-01",
                            "end": "2019-07-31",
                            "val": 2_041_957_000,
                            "fy": 2019,
                            "fp": "FY",
                            "form": "10-K",
                            "filed": "2019-09-30",
                        }
                    ]
                }
            },
        }
        series = _series_for_tags(
            us_gaap,
            [
                "Revenues",
                "RevenueFromContractWithCustomerIncludingAssessedTax",
            ],
        )
        self.assertEqual(series[2019], 2_041_957_000)


def _quarter_facts(spans: list[tuple[str, str, float]], *, fy: int = 2012, filed: str = "2012-10-31") -> list[dict]:
    return [
        {
            "start": start,
            "end": end,
            "val": val,
            "fy": fy,
            "fp": "FY",
            "form": "10-K",
            "filed": filed,
        }
        for start, end, val in spans
    ]


_AAPL_FY2012_DIVIDEND_QUARTERS = [
    ("2011-09-25", "2011-12-31", 0),
    ("2012-01-01", "2012-03-31", 0),
    ("2012-04-01", "2012-06-30", 0),
    ("2012-07-01", "2012-09-29", 2.5e9),
]


class TestQuarterChainPass(unittest.TestCase):
    def test_four_contiguous_quarters_sum_when_no_annual(self):
        us_gaap = {
            "PaymentsOfDividends": {
                "units": {"USD": _quarter_facts(_AAPL_FY2012_DIVIDEND_QUARTERS)}
            }
        }
        series = _series_for_tags(us_gaap, ["PaymentsOfDividends"])
        self.assertEqual(series[2012], 2.5e9)

    def test_earlier_tag_quarter_chain_beats_later_tag_annual(self):
        quarters = _quarter_facts(_AAPL_FY2012_DIVIDEND_QUARTERS)
        annual = {
            "start": "2011-09-25",
            "end": "2012-09-29",
            "val": 9.0e9,
            "fy": 2012,
            "fp": "FY",
            "form": "10-K",
            "filed": "2012-10-31",
        }
        us_gaap = {
            "PaymentsOfDividends": {"units": {"USD": quarters}},
            "PaymentsOfDividendsCommonStock": {"units": {"USD": [annual]}},
        }
        series = _series_for_tags(
            us_gaap,
            ["PaymentsOfDividends", "PaymentsOfDividendsCommonStock"],
        )
        self.assertEqual(series[2012], 2.5e9)

    def test_same_tag_annual_beats_its_quarter_chain(self):
        quarters = _quarter_facts(_AAPL_FY2012_DIVIDEND_QUARTERS)
        annual = {
            "start": "2011-09-25",
            "end": "2012-09-29",
            "val": 9.0e9,
            "fy": 2012,
            "fp": "FY",
            "form": "10-K",
            "filed": "2012-10-31",
        }
        us_gaap = {"PaymentsOfDividends": {"units": {"USD": [*quarters, annual]}}}
        series = _series_for_tags(us_gaap, ["PaymentsOfDividends"])
        self.assertEqual(series[2012], 9.0e9)

    def test_later_tag_annual_fills_year_earlier_tag_lacks(self):
        quarters = _quarter_facts(_AAPL_FY2012_DIVIDEND_QUARTERS[:3])
        annual = {
            "start": "2011-09-25",
            "end": "2012-09-29",
            "val": 9.0e9,
            "fy": 2012,
            "fp": "FY",
            "form": "10-K",
            "filed": "2012-10-31",
        }
        us_gaap = {
            "PaymentsOfDividends": {"units": {"USD": quarters}},
            "PaymentsOfDividendsCommonStock": {"units": {"USD": [annual]}},
        }
        series = _series_for_tags(
            us_gaap,
            ["PaymentsOfDividends", "PaymentsOfDividendsCommonStock"],
        )
        self.assertEqual(series[2012], 9.0e9)

    def test_three_quarters_are_not_a_year(self):
        us_gaap = {
            "PaymentsOfDividends": {
                "units": {"USD": _quarter_facts(_AAPL_FY2012_DIVIDEND_QUARTERS[:3])}
            }
        }
        series = _series_for_tags(us_gaap, ["PaymentsOfDividends"])
        self.assertNotIn(2012, series)

    def test_prefer_shares_does_not_sum_quarters(self):
        us_gaap = {
            "WeightedAverageNumberOfDilutedSharesOutstanding": {
                "units": {
                    "shares": _quarter_facts(
                        [
                            ("2011-09-25", "2011-12-31", 900e6),
                            ("2012-01-01", "2012-03-31", 910e6),
                            ("2012-04-01", "2012-06-30", 920e6),
                            ("2012-07-01", "2012-09-29", 930e6),
                        ]
                    )
                }
            }
        }
        series = _series_for_tags(
            us_gaap,
            ["WeightedAverageNumberOfDilutedSharesOutstanding"],
            prefer_shares=True,
        )
        self.assertNotIn(2012, series)


class TestAresDividendsGolden(unittest.TestCase):
    """ARES #28: PaymentsOfDividends quarter chains beat later Dividends annuals."""

    def test_quarter_chains_beat_equity_statement_dividends(self):
        fy2024 = _quarter_facts(
            [
                ("2024-01-01", "2024-03-31", 16_294_000),
                ("2024-04-01", "2024-06-30", 16_008_000),
                ("2024-07-01", "2024-09-30", 16_242_000),
                ("2024-10-01", "2024-12-31", 16_098_000),
            ],
            fy=2024,
            filed="2025-02-27",
        )
        fy2025 = _quarter_facts(
            [
                ("2025-01-01", "2025-03-31", 21_489_000),
                ("2025-04-01", "2025-06-30", 20_958_000),
                ("2025-07-01", "2025-09-30", 21_095_000),
                ("2025-10-01", "2025-12-31", 21_027_000),
            ],
            fy=2025,
            filed="2026-02-25",
        )
        dividends_annual = [
            _fy_fact("2023-01-01", "2023-12-31", 1_128_911_000, fy=2025, filed="2026-02-25"),
            _fy_fact("2024-01-01", "2024-12-31", 1_457_396_000, fy=2025, filed="2026-02-25"),
            _fy_fact("2025-01-01", "2025-12-31", 2_600_142_000, fy=2025, filed="2026-02-25"),
        ]
        us_gaap = {
            "PaymentsOfDividends": {"units": {"USD": [*fy2024, *fy2025]}},
            "Dividends": {"units": {"USD": dividends_annual}},
        }
        series = _series_for_tags(us_gaap, TAG_PREFS["dividends"])
        self.assertEqual(series[2024], 64_642_000)
        self.assertEqual(series[2025], 84_569_000)


def _fy_fact(
    start: str,
    end: str,
    val: float,
    *,
    fy: int = 2021,
    filed: str = "2022-02-24",
) -> dict:
    return {
        "start": start,
        "end": end,
        "val": val,
        "fy": fy,
        "fp": "FY",
        "form": "10-K",
        "filed": filed,
    }


class TestAnnualEndAnchor(unittest.TestCase):
    """Duration facts for fy=Y must end near E(Y), not a prior-year comparative."""

    def test_exe_like_predecessor_successor_does_not_use_prior_year(self):
        # EXE fy=2021 10-K: short predecessor, 324-day successor, prior-year annuals.
        facts = [
            _fy_fact("2021-01-01", "2021-02-09", -100e6),
            _fy_fact("2021-02-10", "2021-12-31", -500e6),
            _fy_fact("2020-01-01", "2020-12-31", -9_734e6),
            _fy_fact("2019-01-01", "2019-12-31", -308e6),
        ]
        us_gaap = {"NetIncomeLoss": {"units": {"USD": facts}}}
        series = _series_for_tags(us_gaap, ["NetIncomeLoss"])
        self.assertNotIn(2021, series)

        share_facts = [
            _share_entry(start=f["start"], end=f["end"], val=abs(f["val"]), fy=2021, filed=f["filed"])
            for f in facts
        ]
        # Prior-year comparative is the only annual-duration share fact.
        shares = split_adjusted_shares(_shares_payload(share_facts)["facts"]["us-gaap"])
        self.assertNotIn(2021, shares)

    def test_current_year_annual_beats_comparatives(self):
        facts = [
            _fy_fact("2021-01-01", "2021-12-31", 111e6),
            _fy_fact("2020-01-01", "2020-12-31", -9_734e6),
            _fy_fact("2019-01-01", "2019-12-31", -308e6),
        ]
        us_gaap = {"NetIncomeLoss": {"units": {"USD": facts}}}
        series = _series_for_tags(us_gaap, ["NetIncomeLoss"])
        self.assertEqual(series[2021], 111e6)

    def test_one_day_subsequent_event_does_not_block_current_annual(self):
        # Ends 61 days after FYE. Counting it in E(Y) would reject the annual.
        facts = [
            _fy_fact("2021-01-01", "2021-12-31", 111e6),
            _fy_fact("2020-01-01", "2020-12-31", -9_734e6),
            _fy_fact("2022-03-01", "2022-03-02", 1.0, filed="2022-03-02"),
        ]
        us_gaap = {"NetIncomeLoss": {"units": {"USD": facts}}}
        series = _series_for_tags(us_gaap, ["NetIncomeLoss"])
        self.assertEqual(series[2021], 111e6)

    def test_prior_year_quarter_chain_does_not_fill_current_fy(self):
        quarters = _quarter_facts(
            [
                ("2020-01-01", "2020-03-31", -1e6),
                ("2020-04-01", "2020-06-30", -2e6),
                ("2020-07-01", "2020-09-30", -3e6),
                ("2020-10-01", "2020-12-31", -4e6),
            ],
            fy=2021,
            filed="2022-02-24",
        )
        successor = _fy_fact("2021-02-10", "2021-12-31", -500e6)
        us_gaap = {"NetIncomeLoss": {"units": {"USD": [*quarters, successor]}}}
        series = _series_for_tags(us_gaap, ["NetIncomeLoss"])
        self.assertNotIn(2021, series)


class TestCprtRevenueGolden(unittest.TestCase):
    def test_cprt_fy2019_2020_are_annual_scale(self):
        payload = json.loads(CPRT_REVENUE.read_text(encoding="utf-8"))
        _years, statements = map_companyfacts_to_statements(payload)
        r2019 = statements[2019]["revenue"]
        r2020 = statements[2020]["revenue"]
        self.assertAlmostEqual(number(r2019), 2.04e9, delta=0.02 * 2.04e9)
        self.assertAlmostEqual(number(r2020), 2.21e9, delta=0.02 * 2.21e9)
        for year in range(2017, 2027):
            revenue = number(statements[year]["revenue"], year)
            self.assertGreaterEqual(revenue, 1.0e9, msg=year)


def _usd(tag: str, facts: list[dict]) -> dict:
    return {tag: {"units": {"USD": facts}}}


def _lhx_revenue_facts(
    *,
    q4: float = 21_865_000_000,
    ytd: float | None = 16_217_000_000,
) -> list[dict]:
    """LHX-shaped revenue facts. FY2025 has no 12-month fact (#29)."""
    facts = [
        {
            "start": "2023-12-30",
            "end": "2025-01-03",
            "val": 21_325_000_000,
            "fy": 2024,
            "fp": "FY",
            "form": "10-K",
            "filed": "2025-02-14",
        },
        {
            "start": "2025-10-04",
            "end": "2026-01-02",
            "val": q4,
            "fy": 2025,
            "fp": "FY",
            "form": "10-K",
            "filed": "2026-02-12",
        },
        {
            "start": "2023-12-30",
            "end": "2025-01-03",
            "val": 21_325_000_000,
            "fy": 2025,
            "fp": "FY",
            "form": "10-K",
            "filed": "2026-02-12",
        },
        {
            "start": "2024-09-28",
            "end": "2025-01-03",
            "val": 21_325_000_000,
            "fy": 2025,
            "fp": "FY",
            "form": "10-K",
            "filed": "2026-02-12",
        },
    ]
    if ytd is not None:
        facts.append(
            {
                "start": "2025-01-04",
                "end": "2025-10-03",
                "val": ytd,
                "fy": 2025,
                "fp": "Q3",
                "form": "10-Q",
                "filed": "2025-10-24",
            }
        )
    return facts


def _lhx_payload(
    *,
    q4: float = 21_865_000_000,
    ytd: float | None = 16_217_000_000,
) -> dict:
    ni = [
        {
            "start": "2023-12-30",
            "end": "2025-01-03",
            "val": 1_000_000_000,
            "fy": 2024,
            "fp": "FY",
            "form": "10-K",
            "filed": "2025-02-14",
        },
        {
            "start": "2024-12-29",
            "end": "2026-01-02",
            "val": 1_100_000_000,
            "fy": 2025,
            "fp": "FY",
            "form": "10-K",
            "filed": "2026-02-12",
        },
    ]
    return {
        "facts": {
            "us-gaap": {
                **_usd(
                    "RevenueFromContractWithCustomerExcludingAssessedTax",
                    _lhx_revenue_facts(q4=q4, ytd=ytd),
                ),
                **_usd("NetIncomeLoss", ni),
            }
        }
    }


class TestShortContextAnnualRevenue(unittest.TestCase):
    def test_lhx_fy2025_short_context_fills_revenue(self):
        _years, statements = map_companyfacts_to_statements(_lhx_payload())
        self.assertEqual(statements[2025]["revenue"], 21_865_000_000)
        self.assertEqual(statements[2024]["revenue"], 21_325_000_000)

    def test_genuine_q4_is_rejected(self):
        _years, statements = map_companyfacts_to_statements(
            _lhx_payload(q4=5.648e9)
        )
        self.assertIsNone(statements[2025]["revenue"])

    def test_missing_nine_month_ytd_is_rejected(self):
        _years, statements = map_companyfacts_to_statements(
            _lhx_payload(ytd=None)
        )
        self.assertIsNone(statements[2025]["revenue"])

    def test_out_of_band_is_rejected(self):
        _years, statements = map_companyfacts_to_statements(
            _lhx_payload(q4=40e9, ytd=16.2e9)
        )
        self.assertIsNone(statements[2025]["revenue"])

    def test_flag_off_for_other_series(self):
        us_gaap = _usd("NetIncomeLoss", _lhx_revenue_facts())
        series = _series_for_tags(us_gaap, ["NetIncomeLoss"])
        self.assertNotIn(2025, series)


_ARES_CSO_2023 = 300_000_000.0
_ARES_CSO_2024 = 313_170_171.0
_ARES_SUCCESSOR_2024 = 313_169_171.0
_ARES_SHARES_2025 = 327_034_461.0


def _instant_share(end: str, val: float, fy: int, filed: str) -> dict:
    return _share_entry(end=end, val=val, fy=fy, filed=filed)


def _ares_share_nodes(
    *,
    successor_2024: float = _ARES_SUCCESSOR_2024,
    include_2025: bool = True,
) -> dict:
    successor = [
        _instant_share("2023-12-31", _ARES_CSO_2023, 2023, "2024-02-27"),
        _instant_share("2024-12-31", successor_2024, 2024, "2025-02-27"),
    ]
    if include_2025:
        successor.append(
            _instant_share("2025-12-31", _ARES_SHARES_2025, 2025, "2026-02-25")
        )
    return {
        "CommonStockSharesOutstanding": {
            "units": {
                "shares": [
                    _instant_share("2023-12-31", _ARES_CSO_2023, 2023, "2024-02-27"),
                    _instant_share("2024-12-31", _ARES_CSO_2024, 2024, "2025-02-27"),
                ]
            }
        },
        "InvestmentOwnedBalanceShares": {"units": {"shares": successor}},
    }


def _companyfacts(us_gaap: dict) -> dict:
    return {"facts": {"us-gaap": us_gaap}}


def _calendar_quarters(year: int, val: float, filed: str) -> list[dict]:
    spans = [
        (f"{year}-01-01", f"{year}-03-31", val),
        (f"{year}-04-01", f"{year}-06-30", val),
        (f"{year}-07-01", f"{year}-09-30", val),
        (f"{year}-10-01", f"{year}-12-31", val),
    ]
    return _quarter_facts(spans, fy=year, filed=filed)


class TestShareContinuation(unittest.TestCase):
    def test_ares_successor_fills_only_the_missing_year(self):
        shares = split_adjusted_shares(_ares_share_nodes())
        self.assertEqual(shares[2025], _ARES_SHARES_2025)
        self.assertEqual(shares[2024], _ARES_CSO_2024)

    def test_disagreeing_overlap_does_not_fill(self):
        shares = split_adjusted_shares(
            _ares_share_nodes(successor_2024=_ARES_CSO_2024 * 1.02)
        )
        self.assertNotIn(2025, shares)
        self.assertEqual(shares[2024], _ARES_CSO_2024)


class TestDpsDividends(unittest.TestCase):
    def test_ares_candidate_years_blank_aggregate_and_keep_adjusted_dps(self):
        fy2024 = _quarter_facts(
            [
                ("2024-01-01", "2024-03-31", 16_294_000),
                ("2024-04-01", "2024-06-30", 16_008_000),
                ("2024-07-01", "2024-09-30", 16_242_000),
                ("2024-10-01", "2024-12-31", 16_098_000),
            ],
            fy=2024,
            filed="2025-02-27",
        )
        fy2025 = _quarter_facts(
            [
                ("2025-01-01", "2025-03-31", 21_489_000),
                ("2025-04-01", "2025-06-30", 20_958_000),
                ("2025-07-01", "2025-09-30", 21_095_000),
                ("2025-10-01", "2025-12-31", 21_027_000),
            ],
            fy=2025,
            filed="2026-02-25",
        )
        us_gaap = {
            "NetIncomeLoss": {
                "units": {
                    "USD": [
                        _fy_fact("2024-01-01", "2024-12-31", 1e9, fy=2024, filed="2025-02-27"),
                        _fy_fact("2025-01-01", "2025-12-31", 1e9, fy=2025, filed="2026-02-25"),
                    ]
                }
            },
            "StockholdersEquity": {
                "units": {
                    "USD": [
                        _fy_fact("2024-01-01", "2024-12-31", 5e9, fy=2024, filed="2025-02-27"),
                        _fy_fact("2025-01-01", "2025-12-31", 5e9, fy=2025, filed="2026-02-25"),
                    ]
                }
            },
            "PaymentsOfDividends": {"units": {"USD": [*fy2024, *fy2025]}},
            "CommonStockDividendsPerShareDeclared": {
                "units": {
                    "USD/shares": [
                        *_calendar_quarters(2024, 0.93, "2025-02-27"),
                        *_calendar_quarters(2025, 1.12, "2026-02-25"),
                    ]
                }
            },
            **_ares_share_nodes(),
        }
        _years, statements = map_companyfacts_to_statements(_companyfacts(us_gaap))
        self.assertIsNone(statements[2024]["dividends"])
        self.assertIsNone(statements[2025]["dividends"])
        self.assertEqual(statements[2024]["dividends_per_share"], 3.72)
        self.assertEqual(statements[2025]["dividends_per_share"], 4.48)
        self.assertEqual(statements[2025]["shares"], _ARES_SHARES_2025)
        metrics = compute_year(statements[2025], None)
        self.assertAlmostEqual(number(metrics["Dividends per Share"]), 4.48, places=6)
        self.assertIsNone(metrics["Dividends / Net Income"])
        self.assertIsNone(metrics["Dividends / Equity"])

    def test_normal_payer_keeps_the_ladder(self):
        shares = 1_000_000_000.0
        us_gaap = _payer_us_gaap(
            years=(2024, 2025),
            dividends=15.2e9,
            dps=15.0,
            shares=shares,
        )
        _years, statements = map_companyfacts_to_statements(_companyfacts(us_gaap))
        self.assertEqual(statements[2024]["dividends"], 15.2e9)
        self.assertEqual(statements[2025]["dividends"], 15.2e9)
        self.assertIsNone(statements[2024]["dividends_per_share"])
        self.assertIsNone(statements[2025]["dividends_per_share"])

    def test_single_candidate_year_is_not_overridden(self):
        shares = 1_000_000_000.0
        us_gaap = _payer_us_gaap(
            years=(2024, 2025),
            dividends={2024: 1_000_000.0, 2025: 15.0e9},
            dps=15.0,
            shares=shares,
        )
        _years, statements = map_companyfacts_to_statements(_companyfacts(us_gaap))
        self.assertEqual(statements[2024]["dividends"], 1_000_000.0)
        self.assertEqual(statements[2025]["dividends"], 15.0e9)
        self.assertIsNone(statements[2024]["dividends_per_share"])
        self.assertIsNone(statements[2025]["dividends_per_share"])

    def test_zero_falls_through_to_common_stock_tag(self):
        us_gaap = _zero_dividend_us_gaap(common=46e6, dps=0.48)
        _years, statements = map_companyfacts_to_statements(_companyfacts(us_gaap))
        self.assertEqual(statements[2024]["dividends"], 46e6)
        self.assertIsNone(statements[2024]["dividends_per_share"])

    def test_zero_without_dps_stays(self):
        us_gaap = _zero_dividend_us_gaap(common=None, dps=None)
        _years, statements = map_companyfacts_to_statements(_companyfacts(us_gaap))
        self.assertEqual(statements[2024]["dividends"], 0.0)

    def test_zero_with_dps_and_no_later_tag_is_absent(self):
        us_gaap = _zero_dividend_us_gaap(common=None, dps=0.48)
        _years, statements = map_companyfacts_to_statements(_companyfacts(us_gaap))
        self.assertIsNone(statements[2024]["dividends"])
        self.assertIsNone(statements[2024]["dividends_per_share"])

    def test_reject_none_matches_default_on_cprt_revenue(self):
        payload = json.loads(CPRT_REVENUE.read_text())
        us_gaap = payload["facts"]["us-gaap"]
        tags = TAG_PREFS["revenue"]
        self.assertEqual(
            _series_for_tags(us_gaap, tags),
            _series_for_tags(us_gaap, tags, reject=None),
        )

    def test_prior_year_dps_comparative_is_ignored(self):
        shares = 1_000_000_000.0
        us_gaap = _payer_us_gaap(
            years=(2024, 2025),
            dividends=1_000_000.0,
            dps=15.0,
            shares=shares,
        )
        # fy=2025 facts are the prior-year DPS, ending a year before net income.
        us_gaap["CommonStockDividendsPerShareDeclared"]["units"]["USD/shares"] = [
            *_calendar_quarters(2024, 15.0, "2025-02-27"),
            _fy_fact(
                "2024-01-01",
                "2024-12-31",
                15.0,
                fy=2025,
                filed="2026-02-25",
            ),
        ]
        _years, statements = map_companyfacts_to_statements(_companyfacts(us_gaap))
        self.assertEqual(statements[2024]["dividends"], 1_000_000.0)
        self.assertEqual(statements[2025]["dividends"], 1_000_000.0)


def _zero_dividend_us_gaap(*, common: float | None, dps: float | None) -> dict:
    year = 2024
    filed = "2025-02-15"
    us_gaap: dict = {
        "NetIncomeLoss": {
            "units": {
                "USD": [
                    _fy_fact(f"{year}-01-01", f"{year}-12-31", 1e9, fy=year, filed=filed)
                ]
            }
        },
        "PaymentsOfDividends": {
            "units": {
                "USD": [_fy_fact(f"{year}-01-01", f"{year}-12-31", 0, fy=year, filed=filed)]
            }
        },
        "CommonStockSharesOutstanding": {
            "units": {"shares": [_instant_share(f"{year}-12-31", 100_000_000.0, year, filed)]}
        },
    }
    if common is not None:
        us_gaap["PaymentsOfDividendsCommonStock"] = {
            "units": {
                "USD": [
                    _fy_fact(
                        f"{year}-01-01", f"{year}-12-31", common, fy=year, filed=filed
                    )
                ]
            }
        }
    if dps is not None:
        us_gaap["CommonStockDividendsPerShareDeclared"] = {
            "units": {
                "USD/shares": [
                    _fy_fact(f"{year}-01-01", f"{year}-12-31", dps, fy=year, filed=filed)
                ]
            }
        }
    return us_gaap


def _payer_us_gaap(
    *,
    years: tuple[int, ...],
    dividends: float | dict[int, float],
    dps: float,
    shares: float,
) -> dict:
    ni = []
    div = []
    dps_facts = []
    share_facts = []
    for year in years:
        filed = f"{year + 1}-02-15"
        amount = dividends[year] if isinstance(dividends, dict) else dividends
        ni.append(
            _fy_fact(f"{year}-01-01", f"{year}-12-31", 1e9, fy=year, filed=filed)
        )
        div.append(
            _fy_fact(f"{year}-01-01", f"{year}-12-31", amount, fy=year, filed=filed)
        )
        dps_facts.append(
            _fy_fact(f"{year}-01-01", f"{year}-12-31", dps, fy=year, filed=filed)
        )
        share_facts.append(
            _instant_share(f"{year}-12-31", shares, year, filed)
        )
    return {
        "NetIncomeLoss": {"units": {"USD": ni}},
        "PaymentsOfDividends": {"units": {"USD": div}},
        "CommonStockDividendsPerShareDeclared": {"units": {"USD/shares": dps_facts}},
        "CommonStockSharesOutstanding": {"units": {"shares": share_facts}},
    }


JNJ_DIVIDENDS = FIXTURES / "jnj_dividends_companyfacts.json"


class TestJnjDividendsGolden(unittest.TestCase):
    """Issue #32: JNJ tags cash-flow dividends only as PaymentsOfOrdinaryDividends.

    10-K (FY2025, filed 2026-02-11): dividends to shareholders $11,770M /
    $11,823M / $12,381M and cash dividends paid per share $4.70 / $4.91 /
    $5.14 for FY2023 / FY2024 / FY2025. DPS here is dividends / diluted
    weighted shares, so it runs up to ~2.5% below the basic-share 10-K figure.
    """

    def test_jnj_dividends_and_dps_match_10k(self):
        from app.metrics import compute_year

        payload = json.loads(JNJ_DIVIDENDS.read_text(encoding="utf-8"))
        _years, statements = map_companyfacts_to_statements(payload)
        expected = {
            2023: (11_770_000_000, 4.70),
            2024: (11_823_000_000, 4.91),
            2025: (12_381_000_000, 5.14),
        }
        for year, (dividends, dps_10k) in expected.items():
            self.assertEqual(statements[year]["dividends"], dividends, msg=year)
            dps = compute_year(statements[year], None)["Dividends per Share"]
            self.assertIsNotNone(dps, msg=year)
            self.assertAlmostEqual(number(dps), dps_10k, delta=0.025 * dps_10k, msg=year)

    def test_ordinary_dividends_tag_is_last_resort(self):
        def annual(val: float) -> dict:
            return _fy_fact("2025-01-01", "2025-12-31", val, fy=2025, filed="2026-02-20")

        us_gaap = {
            "PaymentsOfDividends": {"units": {"USD": [annual(100.0)]}},
            "PaymentsOfOrdinaryDividends": {"units": {"USD": [annual(90.0)]}},
        }
        series = _series_for_tags(us_gaap, TAG_PREFS["dividends"])
        self.assertEqual(series[2025], 100.0)
        del us_gaap["PaymentsOfDividends"]
        series = _series_for_tags(us_gaap, TAG_PREFS["dividends"])
        self.assertEqual(series[2025], 90.0)


class TestDividendUpperBound(unittest.TestCase):
    """Issue #33: cash-flow aggregate above 1.5 x declared DPS x shares is blank."""

    shares = 1_000_000_000.0

    def _statements(self, dividends):
        us_gaap = _payer_us_gaap(
            years=(2024, 2025), dividends=dividends, dps=1.0, shares=self.shares
        )
        _years, statements = map_companyfacts_to_statements(_companyfacts(us_gaap))
        return statements

    def test_constant_is_one_and_a_half(self):
        self.assertEqual(MAX_DIVIDEND_TO_DPS_SHARES_RATIO, 1.5)

    def test_above_ratio_blanks_aggregate_and_payouts_keeps_dps(self):
        st = self._statements({2024: 1.2e9, 2025: 2.0e9})
        self.assertEqual(st[2024]["dividends"], 1.2e9)
        self.assertIsNone(st[2025]["dividends"])
        self.assertEqual(st[2025]["dividends_per_share"], 1.0)
        metrics = compute_year(st[2025], None)
        self.assertEqual(metrics["Dividends per Share"], 1.0)
        self.assertIsNone(metrics["Dividends / Net Income"])
        self.assertIsNone(metrics["Dividends / Equity"])

    def test_at_ratio_keeps_aggregate(self):
        st = self._statements(1.5e9)
        self.assertEqual(st[2025]["dividends"], 1.5e9)
        self.assertAlmostEqual(number(compute_year(st[2025], None)["Dividends / Net Income"]), 1.5)

    def test_quarterly_rate_tag_does_not_blank(self):
        # DPS tag holds one quarter's rate: cash is ~4x DPS x shares.
        st = self._statements(3.9e9)
        self.assertEqual(st[2025]["dividends"], 3.9e9)

    def test_unit_scale_gap_does_not_blank(self):
        st = self._statements(100e9)
        self.assertEqual(st[2025]["dividends"], 100e9)

    def test_instant_dps_fact_is_ignored(self):
        us_gaap = _payer_us_gaap(
            years=(2024, 2025), dividends=4.0e9, dps=4.0, shares=self.shares
        )
        us_gaap["CommonStockDividendsPerShareDeclared"]["units"]["USD/shares"] = [
            {"end": "2026-01-04", "val": 1.0, "fy": 2025, "fp": "FY", "form": "10-K", "filed": "2026-02-15"},
        ]
        us_gaap["CommonStockDividendsPerShareCashPaid"] = {
            "units": {"USD/shares": [_fy_fact("2025-01-01", "2025-12-31", 4.0, fy=2025, filed="2026-02-15")]}
        }
        self.assertEqual(_dividends_per_share_aligned(us_gaap)[2025], 4.0)

    def test_tiny_first_dps_tag_yields_to_later_tag(self):
        us_gaap = _payer_us_gaap(
            years=(2024,), dividends=3.8e9, dps=0.01, shares=self.shares
        )
        us_gaap["CommonStockDividendsPerShareCashPaid"] = {
            "units": {"USD/shares": [_fy_fact("2024-01-01", "2024-12-31", 3.84, fy=2024, filed="2025-02-15")]}
        }
        self.assertEqual(_dividends_per_share_aligned(us_gaap)[2024], 3.84)


MCD_SHARES = FIXTURES / "mcd_shares_companyfacts.json"
COP_SHARES = FIXTURES / "cop_shares_companyfacts.json"


def _cover(accn: str, end: str, val: float, fy: int) -> dict:
    return {"end": end, "val": val, "accn": accn, "fy": fy, "fp": "FY", "form": "10-K", "filed": end}


def _share_fact(accn: str, start: str, end: str, val: float, fy: int, filed: str) -> dict:
    return {"start": start, "end": end, "val": val, "accn": accn, "fy": fy, "fp": "FY", "form": "10-K", "filed": filed}


class TestShareUnitScale(unittest.TestCase):
    """Issue #34: share facts tagged without their thousands/millions scale."""

    def test_mcd_shares_and_dps_match_10k(self):
        payload = json.loads(MCD_SHARES.read_text(encoding="utf-8"))
        _years, statements = map_companyfacts_to_statements(payload)
        # 10-K weighted diluted shares (millions): 732.3 / 721.9 / 716.4.
        self.assertEqual(statements[2023]["shares"], 732_300_000)
        self.assertEqual(statements[2024]["shares"], 721_900_000)
        self.assertEqual(statements[2025]["shares"], 716_400_000)
        self.assertEqual(statements[2022]["shares"], 741_300_000)
        # 10-K dividends declared per share: $6.23 / $6.78 / $7.17 (FY2023-25).
        # Derived DPS is dividends / diluted shares, ~0.5% under.
        for year, dps_10k in ((2023, 6.23), (2024, 6.78), (2025, 7.17)):
            dps = compute_year(statements[year], None)["Dividends per Share"]
            self.assertAlmostEqual(number(dps), dps_10k, delta=0.01 * dps_10k, msg=year)

    def test_cop_thousands_and_overscaled_years(self):
        payload = json.loads(COP_SHARES.read_text(encoding="utf-8"))
        shares = split_adjusted_shares(rescale_share_facts(payload))
        for year in (2010, 2011, 2012, 2013, 2014):
            self.assertTrue(1.0e9 < shares[year] < 1.6e9, msg=(year, shares[year]))

    def _payload(self, facts: list[dict], covers: list[dict]) -> dict:
        return {
            "facts": {
                "us-gaap": {"WeightedAverageNumberOfDilutedSharesOutstanding": {"units": {"shares": facts}}},
                "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": covers}}},
            }
        }

    def _vals(self, payload: dict) -> list[float]:
        node = rescale_share_facts(payload)["WeightedAverageNumberOfDilutedSharesOutstanding"]
        return [e["val"] for e in node["units"]["shares"]]

    def test_millions_fact_is_rescaled_against_its_cover(self):
        payload = self._payload(
            [
                _share_fact("a1", "2022-01-01", "2022-12-31", 741_300_000, 2022, "2023-02-24"),
                _share_fact("a2", "2023-01-01", "2023-12-31", 732.3, 2023, "2024-02-22"),
            ],
            [_cover("a1", "2023-01-31", 731_496_951, 2022), _cover("a2", "2024-01-31", 722_051_488, 2023)],
        )
        self.assertEqual(self._vals(payload), [741_300_000, 732_300_000])

    def test_misscaled_cover_does_not_move_a_correct_fact(self):
        payload = self._payload(
            [
                _share_fact("a1", "2022-01-01", "2022-12-31", 92_700_000, 2022, "2023-02-24"),
                _share_fact("a2", "2023-01-01", "2023-12-31", 89_500_000, 2023, "2024-02-22"),
            ],
            [_cover("a1", "2023-01-31", 89_900_000, 2022), _cover("a2", "2024-01-31", 89_932_185_000, 2023)],
        )
        self.assertEqual(self._vals(payload), [92_700_000, 89_500_000])

    def test_hundredfold_typo_and_real_split_are_not_scale_errors(self):
        payload = self._payload(
            [
                _share_fact("a1", "2022-01-01", "2022-12-31", 800_000_000, 2022, "2023-02-24"),
                _share_fact("a2", "2023-01-01", "2023-12-31", 8_000_000, 2023, "2024-02-22"),
                _share_fact("a3", "2024-01-01", "2024-12-31", 16_000_000_000, 2024, "2025-02-22"),
            ],
            [
                _cover("a1", "2023-01-31", 800_000_000, 2022),
                _cover("a2", "2024-01-31", 800_000_000, 2023),
                _cover("a3", "2025-01-31", 800_000_000, 2024),  # 20:1 split after the cover date
            ],
        )
        self.assertEqual(self._vals(payload), [800_000_000, 8_000_000, 16_000_000_000])

    def test_filer_always_on_another_unit_is_left_alone(self):
        payload = self._payload(
            [
                _share_fact("a1", "2022-01-01", "2022-12-31", 1_600_000, 2022, "2023-02-24"),
                _share_fact("a2", "2023-01-01", "2023-12-31", 1_580_000, 2023, "2024-02-22"),
            ],
            [_cover("a1", "2023-01-31", 1_400_000_000, 2022), _cover("a2", "2024-01-31", 1_390_000_000, 2023)],
        )
        self.assertEqual(self._vals(payload), [1_600_000, 1_580_000])


class TestMissingShareTagsAndComparatives(unittest.TestCase):
    """Issues #234 and #235: missing share tags and later-10-K comparative backfill."""

    def test_pm_fy2015_2016_singular_basic_and_diluted_tag(self):
        payload = {
            "facts": {
                "us-gaap": {
                    "WeightedAverageNumberOfDilutedSharesOutstanding": {
                        "units": {
                            "shares": [
                                _share_fact("0001413329-18-000014", "2017-01-01", "2017-12-31", 1_551_000_000, 2017, "2018-02-16"),
                            ]
                        }
                    },
                    "WeightedAverageNumberOfShareOutstandingBasicAndDiluted": {
                        "units": {
                            "shares": [
                                _share_fact("0001413329-16-000076", "2015-01-01", "2015-12-31", 1_549_000_000, 2015, "2016-02-17"),
                                _share_fact("0001413329-17-000014", "2015-01-01", "2015-12-31", 1_549_000_000, 2016, "2017-02-14"),
                                _share_fact("0001413329-17-000014", "2016-01-01", "2016-12-31", 1_551_000_000, 2016, "2017-02-14"),
                            ]
                        }
                    },
                }
            }
        }
        _years, statements = map_companyfacts_to_statements(payload)
        self.assertEqual(statements[2015]["shares"], 1_549_000_000)
        self.assertEqual(statements[2016]["shares"], 1_551_000_000)
        self.assertEqual(statements[2017]["shares"], 1_551_000_000)

    def test_wday_fy2015_2021_singular_basic_and_diluted_tag(self):
        wday_years = [
            (2015, "2014-02-01", "2015-01-31", 183_702_000, "0001327811-15-000006", "2015-03-25"),
            (2016, "2015-02-01", "2016-01-31", 190_016_000, "0001327811-16-000032", "2016-03-22"),
            (2017, "2016-02-01", "2017-01-31", 198_214_000, "0001327811-17-000010", "2017-03-20"),
            (2018, "2017-02-01", "2018-01-31", 207_774_000, "0001327811-18-000014", "2018-03-14"),
            (2019, "2018-02-01", "2019-01-31", 216_789_000, "0001327811-19-000015", "2019-03-18"),
            (2020, "2019-02-01", "2020-01-31", 227_185_000, "0001327811-20-000016", "2020-03-03"),
            (2021, "2020-02-01", "2021-01-31", 237_019_000, "0001327811-21-000018", "2021-03-02"),
        ]
        payload = {
            "facts": {
                "us-gaap": {
                    "WeightedAverageNumberOfShareOutstandingBasicAndDiluted": {
                        "units": {
                            "shares": [
                                _share_fact(accn, start, end, val, fy - 1, filed)
                                for fy, start, end, val, accn, filed in wday_years
                            ]
                        }
                    }
                }
            }
        }
        _years, statements = map_companyfacts_to_statements(payload)
        for fy, _s, _e, val, _a, _f in wday_years:
            self.assertEqual(statements[fy]["shares"], val, msg=fy)

    def test_lp_units_tag_fills_when_stock_tags_absent(self):
        payload = {
            "facts": {
                "us-gaap": {
                    "WeightedAverageLimitedPartnershipUnitsOutstanding": {
                        "units": {
                            "shares": [
                                _share_fact("0001404912-16-000008", "2015-01-01", "2015-12-31", 448_730_971, 2015, "2016-02-26"),
                                _share_fact("0001404912-17-000006", "2016-01-01", "2016-12-31", 456_180_120, 2016, "2017-02-24"),
                            ]
                        }
                    }
                }
            }
        }
        _years, statements = map_companyfacts_to_statements(payload)
        self.assertEqual(statements[2015]["shares"], 448_730_971)
        self.assertEqual(statements[2016]["shares"], 456_180_120)

    def test_pru_2015_2016_comparative_backfill(self):
        payload = {
            "facts": {
                "us-gaap": {
                    "WeightedAverageNumberOfDilutedSharesOutstanding": {
                        "units": {
                            "shares": [
                                _share_fact("0001137774-18-000012", "2015-01-01", "2015-12-31", 460_400_000, 2017, "2018-02-16"),
                                _share_fact("0001137774-18-000012", "2016-01-01", "2016-12-31", 446_600_000, 2017, "2018-02-16"),
                                _share_fact("0001137774-19-000010", "2016-01-01", "2016-12-31", 446_600_000, 2018, "2019-02-15"),
                                _share_fact("0001137774-18-000012", "2017-01-01", "2017-12-31", 436_000_000, 2017, "2018-02-16"),
                            ]
                        }
                    }
                }
            }
        }
        _years, statements = map_companyfacts_to_statements(payload)
        self.assertEqual(statements[2015]["shares"], 460_400_000)
        self.assertEqual(statements[2016]["shares"], 446_600_000)
        self.assertEqual(statements[2017]["shares"], 436_000_000)

    def test_vrt_2018_2019_comparative_backfill(self):
        payload = {
            "facts": {
                "us-gaap": {
                    "WeightedAverageNumberOfDilutedSharesOutstanding": {
                        "units": {
                            "shares": [
                                _share_fact("0001674101-21-000012", "2018-01-01", "2018-12-31", 118_261_955, 2020, "2021-03-01"),
                                _share_fact("0001674101-21-000012", "2019-01-01", "2019-12-31", 118_261_955, 2020, "2021-03-01"),
                                _share_fact("0001674101-22-000010", "2019-01-01", "2019-12-31", 118_261_955, 2021, "2022-03-01"),
                                _share_fact("0001674101-21-000012", "2020-01-01", "2020-12-31", 307_076_397, 2020, "2021-03-01"),
                            ]
                        }
                    }
                }
            }
        }
        _years, statements = map_companyfacts_to_statements(payload)
        self.assertEqual(statements[2018]["shares"], 118_261_955)
        self.assertEqual(statements[2019]["shares"], 118_261_955)
        self.assertEqual(statements[2020]["shares"], 307_076_397)

    def test_own_10k_beats_later_comparative(self):
        payload = {
            "facts": {
                "us-gaap": {
                    "WeightedAverageNumberOfDilutedSharesOutstanding": {
                        "units": {
                            "shares": [
                                _share_fact("a-2020", "2019-01-01", "2019-12-31", 222_000_000, 2020, "2021-02-20"),
                                _share_fact("a-2020", "2020-01-01", "2020-12-31", 230_000_000, 2020, "2021-02-20"),
                            ]
                        }
                    },
                    "WeightedAverageNumberOfSharesOutstandingBasic": {
                        "units": {
                            "shares": [
                                _share_fact("a-2019", "2019-01-01", "2019-12-31", 111_000_000, 2019, "2020-02-20"),
                            ]
                        }
                    },
                }
            }
        }
        _years, statements = map_companyfacts_to_statements(payload)
        self.assertEqual(statements[2019]["shares"], 111_000_000)


def _instant(end: str, val: float, fy: int, filed: str, accn: str) -> dict:
    return {
        "end": end,
        "val": val,
        "fy": fy,
        "fp": "FY",
        "form": "10-K",
        "filed": filed,
        "accn": accn,
    }


class TestTangibleBookComparativeBackfill(unittest.TestCase):
    """Issue #243: goodwill, other intangibles, and preferred use the #235 backfill."""

    def _payload(self, intangibles: list[dict]) -> dict:
        revenue = [
            {
                "start": "2024-09-29",
                "end": "2025-09-27",
                "val": 416_161_000_000,
                "fy": 2025,
                "fp": "FY",
                "form": "10-K",
                "filed": "2025-10-31",
                "accn": "aapl-2025",
            },
            {
                "start": "2025-09-28",
                "end": "2026-09-26",
                "val": 435_617_000_000,
                "fy": 2026,
                "fp": "FY",
                "form": "10-K",
                "filed": "2026-10-31",
                "accn": "aapl-2026",
            },
        ]
        return {
            "facts": {
                "us-gaap": {
                    "Revenues": {"units": {"USD": revenue}},
                    "IntangibleAssetsNetExcludingGoodwill": {"units": {"USD": intangibles}},
                }
            }
        }

    def test_aapl_fy2025_other_intangibles_from_later_10k(self):
        payload = self._payload(
            [
                _instant("2025-09-27", 13_301_000_000, 2026, "2026-10-31", "aapl-2026"),
                _instant("2026-09-26", 25_700_000_000, 2026, "2026-10-31", "aapl-2026"),
            ]
        )
        _years, statements = map_companyfacts_to_statements(payload)
        self.assertEqual(statements[2025]["intangibles_ex_goodwill"], 13_301_000_000)
        self.assertEqual(statements[2026]["intangibles_ex_goodwill"], 25_700_000_000)
        self.assertIsNone(statements[2025]["goodwill"])
        self.assertIsNone(statements[2025]["preferred_stock"])

    def test_own_10k_beats_later_comparative(self):
        payload = self._payload(
            [
                _instant("2025-09-27", 1_000, 2025, "2025-10-31", "aapl-2025"),
                _instant("2025-09-27", 13_301_000_000, 2026, "2026-10-31", "aapl-2026"),
                _instant("2026-09-26", 25_700_000_000, 2026, "2026-10-31", "aapl-2026"),
            ]
        )
        _years, statements = map_companyfacts_to_statements(payload)
        self.assertEqual(statements[2025]["intangibles_ex_goodwill"], 1_000)

    def test_missing_component_stays_absent(self):
        payload = self._payload([])
        _years, statements = map_companyfacts_to_statements(payload)
        self.assertIsNone(statements[2025]["intangibles_ex_goodwill"])
        self.assertIsNone(statements[2025]["goodwill"])
        self.assertIsNone(statements[2025]["preferred_stock"])
