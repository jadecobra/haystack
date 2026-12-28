"""Golden cases for the non-overlapping debt ladder."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from app.edgar import (
    compose_debt,
    map_companyfacts_to_statements,
    normalize_fiscal_years,
)


def _usd(fy: int, val: float) -> dict:
    return {
        "end": f"{fy}-12-31",
        "val": val,
        "fy": fy,
        "fp": "FY",
        "form": "10-K",
        "filed": f"{fy + 1}-02-01",
    }


def _gaap(**tags: list[dict]) -> dict:
    return {tag: {"units": {"USD": entries}} for tag, entries in tags.items()}


class TestComposeDebtRealGoldens(unittest.TestCase):
    """Trimmed live companyfacts (ladder tags + Liabilities, FY2025 annual only)."""

    FIXTURES = Path(__file__).resolve().parent / "fixtures"

    def _load(self, name: str) -> dict:
        return json.loads((self.FIXTURES / name).read_text(encoding="utf-8"))

    def test_cmg_known_zero_debt(self):
        # Chipotle FY2025 10-K: LongTermDebt explicitly 0, Liabilities 6.16B.
        # No interest-expense annual fact that year, so materiality does not
        # downgrade the explicit zero.
        payload = self._load("cmg_debt_fy2025_companyfacts.json")
        totals, states = compose_debt(payload["facts"]["us-gaap"])
        self.assertEqual(totals[2025], 0.0)
        self.assertEqual(states[2025], "zero")
        _years, statements = map_companyfacts_to_statements(payload)
        self.assertEqual(statements[2025]["debt"], 0.0)
        self.assertEqual(statements[2025]["debt_state"], "zero")

    def test_aapl_levered_no_double_count(self):
        # Apple FY2025: LongTermDebt 90.678B (= noncurrent 78.328B + current
        # 12.350B, not added again) + CommercialPaper 7.979B = 98.657B.
        payload = self._load("aapl_debt_fy2025_companyfacts.json")
        totals, states = compose_debt(payload["facts"]["us-gaap"])
        self.assertEqual(totals[2025], 98_657_000_000.0)
        self.assertEqual(states[2025], "positive")

    def test_unknown_path_through_statements(self):
        payload = {
            "facts": {
                "us-gaap": {
                    "NetIncomeLoss": {"units": {"USD": [_usd(2024, 10.0)]}},
                }
            }
        }
        _years, statements = map_companyfacts_to_statements(payload)
        self.assertIsNone(statements[2024]["debt"])
        self.assertEqual(statements[2024]["debt_state"], "unknown")

    def test_ddog_convertible_notes_only(self):
        # Datadog FY2025: no v1 ladder tags. ConvertibleLongTermNotesPayable
        # 983,449,000 is the debt total. InterestExpenseNonoperating is
        # positive and does not change a positive state.
        payload = self._load("ddog_debt_fy2025_companyfacts.json")
        convertible = 983_449_000.0
        totals, states = compose_debt(payload["facts"]["us-gaap"])
        self.assertEqual(totals[2025], convertible)
        self.assertEqual(states[2025], "positive")
        _years, statements = map_companyfacts_to_statements(payload)
        self.assertEqual(statements[2025]["debt"], convertible)
        self.assertEqual(statements[2025]["debt_state"], "positive")

    def test_ford_interest_without_ladder_is_not_zero(self):
        # Ford FY2025 us-gaap has Liabilities and InterestExpenseNonoperating
        # and none of the debt ladder tags. Liabilities-only would be zero;
        # interest above 0.15% of revenue downgrades that to unknown.
        # Debt total stays unset.
        payload = self._load("f_debt_fy2025_companyfacts.json")
        totals, states = compose_debt(payload["facts"]["us-gaap"])
        self.assertNotIn(2025, totals)
        self.assertNotEqual(states[2025], "zero")
        self.assertEqual(states[2025], "unknown")
        _years, statements = map_companyfacts_to_statements(payload)
        self.assertIsNone(statements[2025]["debt"])
        self.assertEqual(statements[2025]["debt_state"], "unknown")

    def test_txt_material_interest_is_unknown(self):
        # Textron FY2025: no debt-ladder total. InterestIncomeExpenseNet is
        # a net expense above 0.15% of revenue, so liabilities-only is unknown.
        payload = self._load("txt_debt_fy2025_companyfacts.json")
        _totals, states = compose_debt(payload["facts"]["us-gaap"])
        self.assertEqual(states[2025], "unknown")

    def test_ttd_immaterial_interest_stays_zero(self):
        # The Trade Desk FY2025: no debt-ladder tags. Interest is at or below
        # 0.15% of revenue and there is no maturity schedule, so zero stands.
        payload = self._load("ttd_debt_fy2025_companyfacts.json")
        _totals, states = compose_debt(payload["facts"]["us-gaap"])
        self.assertEqual(states[2025], "zero")

    def test_lulu_line_of_credit_zero_only_is_zero(self):
        # lululemon FY2025 (ended 2026-02-01, normalized to 2026): the only
        # ladder fact is LineOfCredit = 0. That partial zero follows the
        # no-ladder path. Liabilities is reported and interest is not material,
        # so the state is zero. Total stays 0.0.
        payload = self._load("lulu_debt_fy2025_companyfacts.json")
        normalized = normalize_fiscal_years(payload)
        totals, states = compose_debt(normalized["facts"]["us-gaap"])
        self.assertEqual(totals[2026], 0.0)
        self.assertEqual(states[2026], "zero")

    def test_cprt_no_ladder_immaterial_interest_is_zero(self):
        # Copart FY2026: no debt-ladder tags. Liabilities is reported.
        # InterestPaidNet is at or below 0.15% of revenue once the
        # including-assessed-tax fallback supplies revenue, so zero stands.
        payload = self._load("cprt_debt_fy2026_companyfacts.json")
        _totals, states = compose_debt(payload["facts"]["us-gaap"])
        self.assertEqual(states[2026], "zero")

    def test_cprt_revenue_falls_back_to_including_assessed_tax(self):
        payload = self._load("cprt_debt_fy2026_companyfacts.json")
        _years, statements = map_companyfacts_to_statements(payload)
        self.assertEqual(statements[2026]["revenue"], 4_666_209_000.0)

    def test_revenue_fallback_does_not_override_earlier_tag(self):
        # Same FY: Revenues wins over the including-assessed-tax fallback.
        payload = {
            "facts": {
                "us-gaap": _gaap(
                    Revenues=[_usd(2024, 100.0)],
                    RevenueFromContractWithCustomerIncludingAssessedTax=[
                        _usd(2024, 120.0)
                    ],
                    NetIncomeLoss=[_usd(2024, 1.0)],
                )
            }
        }
        _years, statements = map_companyfacts_to_statements(payload)
        self.assertEqual(statements[2024]["revenue"], 100.0)

    def test_lite_identical_current_and_short_term_not_double_counted(self):
        # LITE FY2025-FY2026: LongTermDebtCurrent and ShortTermBorrowings carry
        # the exact same value with LongTermDebt and DebtCurrent absent.
        # Omit DebtLongtermAndShorttermCombinedAmount on FY2025 so standard
        # itself must avoid double-counting.
        def _fact(fy: int, end: str, filed: str, val: float) -> dict:
            return {
                "end": end,
                "val": val,
                "fy": fy,
                "fp": "FY",
                "form": "10-K",
                "filed": filed,
            }

        payload = {
            "facts": {
                "us-gaap": _gaap(
                    LongTermDebtNoncurrent=[
                        _fact(2025, "2025-06-28", "2025-08-19", 2_562_600_000.0),
                        _fact(2026, "2026-06-27", "2026-08-17", 40_500_000.0),
                    ],
                    LongTermDebtCurrent=[
                        _fact(2025, "2025-06-28", "2025-08-19", 10_600_000.0),
                        _fact(2026, "2026-06-27", "2026-08-17", 1_596_900_000.0),
                    ],
                    ShortTermBorrowings=[
                        _fact(2025, "2025-06-28", "2025-08-19", 10_600_000.0),
                        _fact(2026, "2026-06-27", "2026-08-17", 1_596_900_000.0),
                    ],
                    DebtLongtermAndShorttermCombinedAmount=[
                        _fact(2026, "2026-06-27", "2026-08-17", 1_637_400_000.0),
                    ],
                    Liabilities=[
                        _fact(2025, "2025-06-28", "2025-08-19", 3_084_000_000.0),
                        _fact(2026, "2026-06-27", "2026-08-17", 2_663_600_000.0),
                    ],
                )
            }
        }
        totals, states = compose_debt(payload["facts"]["us-gaap"])
        self.assertEqual(totals[2025], 2_573_200_000.0)
        self.assertEqual(totals[2026], 1_637_400_000.0)
        self.assertEqual(states[2025], "positive")
        self.assertEqual(states[2026], "positive")
        _years, statements = map_companyfacts_to_statements(payload)
        self.assertEqual(statements[2025]["debt"], 2_573_200_000.0)
        self.assertEqual(statements[2026]["debt"], 1_637_400_000.0)
        self.assertEqual(statements[2026]["total_liabilities"], 2_663_600_000.0)


def _instant(end: str, val: float, fy: int, filed: str) -> dict:
    return {
        "end": end,
        "val": val,
        "fy": fy,
        "fp": "FY",
        "form": "10-K",
        "filed": filed,
    }


class TestStaleInstantEndDates(unittest.TestCase):
    def test_adi_ignores_stale_short_term_borrowings(self):
        us_gaap = _gaap(
            ShortTermBorrowings=[_instant("2014-07-22", 2_000_000_000.0, 2015, "2015-11-24")],
            UnsecuredLongTermDebt=[_instant("2015-10-31", 498_497_000.0, 2015, "2015-11-24")],
        )
        totals, states = compose_debt(us_gaap)
        self.assertEqual(totals[2015], 498_497_000.0)
        self.assertEqual(states[2015], "positive")

    def test_akam_ignores_stale_senior_notes(self):
        us_gaap = _gaap(
            SeniorNotes=[
                _instant("2004-01-31", 200_000_000.0, 2010, "2011-03-01"),
                _instant("2004-01-31", 200_000_000.0, 2011, "2012-02-29"),
            ],
            Liabilities=[
                _instant("2010-12-31", 175_071_000.0, 2010, "2011-03-01"),
                _instant("2011-12-31", 189_251_000.0, 2011, "2012-02-29"),
            ],
        )
        totals, states = compose_debt(us_gaap)
        self.assertNotIn(2010, totals)
        self.assertNotIn(2011, totals)
        self.assertEqual(states[2010], "zero")
        self.assertEqual(states[2011], "zero")

    def test_csgp_ignores_stale_carrying_amount_for_zero_debt(self):
        us_gaap = _gaap(
            DebtInstrumentCarryingAmount=[
                _instant("2016-12-31", 345_000_000.0, 2017, "2018-02-23")
            ],
            LongTermDebtNoncurrent=[_instant("2017-12-31", 0.0, 2017, "2018-02-23")],
            LongTermDebtCurrent=[_instant("2017-12-31", 0.0, 2017, "2018-02-23")],
            Liabilities=[_instant("2017-12-31", 222_191_000.0, 2017, "2018-02-23")],
        )
        totals, states = compose_debt(us_gaap)
        self.assertEqual(totals[2017], 0.0)
        self.assertEqual(states[2017], "zero")

    def test_psa_ignores_stale_short_term_borrowings(self):
        us_gaap = _gaap(
            ShortTermBorrowings=[_instant("2013-12-31", 700_000_000.0, 2014, "2015-02-25")],
            NotesPayable=[_instant("2014-12-31", 64_364_000.0, 2014, "2015-02-25")],
            Liabilities=[_instant("2014-12-31", 311_505_000.0, 2014, "2015-02-25")],
        )
        totals, states = compose_debt(us_gaap)
        self.assertEqual(totals[2014], 64_364_000.0)
        self.assertEqual(states[2014], "positive")

    def test_52_53_week_early_january_instant_is_kept(self):
        us_gaap = _gaap(
            LongTermDebt=[_instant("2026-01-03", 500_000_000.0, 2025, "2026-02-20")],
        )
        totals, states = compose_debt(us_gaap)
        self.assertEqual(totals[2025], 500_000_000.0)
        self.assertEqual(states[2025], "positive")
