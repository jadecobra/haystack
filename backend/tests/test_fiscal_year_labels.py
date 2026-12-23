"""Fiscal-year labels come from the period end, not the filer's ``fy`` (#50)."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from app.edgar import map_companyfacts_to_statements

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def _load(name: str) -> dict:
    return json.loads((FIXTURES / f"{name}_fy_label_companyfacts.json").read_text())


class TestGoldens(unittest.TestCase):
    def test_stx_no_future_year_and_fy2025_present(self):
        years, st = map_companyfacts_to_statements(_load("stx"))
        self.assertEqual(years[:3], [2026, 2025, 2024])
        self.assertLessEqual(max(years), 2026)
        self.assertEqual(st[2026]["revenue"], 12_195_000_000)  # FY ended 2026-07-03
        self.assertEqual(st[2025]["revenue"], 9_097_000_000)  # 10-K tagged fy=2027
        self.assertEqual(st[2024]["revenue"], 6_551_000_000)

    def test_frt_fy2025_labelled_2025(self):
        years, st = map_companyfacts_to_statements(_load("frt"))
        self.assertEqual(years[:2], [2025, 2024])
        self.assertEqual(st[2025]["revenue"], 1_278_975_000)  # 10-K tagged fy=2024
        self.assertEqual(st[2024]["revenue"], 1_202_452_000)

    def test_aapl_52_53_week_unchanged(self):
        years, st = map_companyfacts_to_statements(_load("aapl"))
        self.assertEqual(years[:2], [2025, 2024])
        self.assertEqual(st[2025]["revenue"], 416_161_000_000)
        self.assertEqual(st[2024]["revenue"], 391_035_000_000)

    def test_ko_calendar_year_unchanged(self):
        years, st = map_companyfacts_to_statements(_load("ko"))
        self.assertEqual(years[:2], [2025, 2024])
        self.assertEqual(st[2025]["revenue"], 47_941_000_000)
        self.assertEqual(st[2024]["revenue"], 47_061_000_000)


if __name__ == "__main__":
    unittest.main()
