"""Total liabilities when the Liabilities tag is missing (issue #86)."""

from __future__ import annotations

import unittest

from app.edgar import map_companyfacts_to_statements


def _usd(fy: int, val: float) -> dict:
    return {
        "end": f"{fy}-12-31",
        "val": val,
        "fy": fy,
        "fp": "FY",
        "form": "10-K",
        "filed": f"{fy + 1}-02-15",
    }


def _facts(**tags: list[dict]) -> dict:
    us_gaap = {tag: {"units": {"USD": entries}} for tag, entries in tags.items()}
    return {"facts": {"us-gaap": us_gaap}}


class TestMissingLiabilitiesTag(unittest.TestCase):
    def test_below_debt_is_a_dash_and_warns(self):
        payload = _facts(
            NetIncomeLoss=[_usd(2024, 1)],
            Liabilities=[_usd(2024, 10)],
            LongTermDebt=[_usd(2024, 40)],
        )
        with self.assertLogs("app.edgar", level="WARNING") as logs:
            _years, statements = map_companyfacts_to_statements(payload)
        self.assertIsNone(statements[2024]["total_liabilities"])
        self.assertTrue(any("below debt" in line for line in logs.output))
        self.assertTrue(any("2024" in line for line in logs.output))
