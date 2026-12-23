"""Owner earnings composition: capex, maintenance proxy, OCF fallbacks."""

from __future__ import annotations

import unittest

from app.edgar import _owner_earnings


class TestFixtureOwnerEarnings(unittest.TestCase):
    def test_fixture_owner_earnings_uses_formula(self):
        from app.fixture import AAPL_CAPEX, AAPL_DA, AAPL_OCF, AAPL_STATEMENTS

        oe = _owner_earnings(AAPL_OCF, AAPL_CAPEX, AAPL_DA)
        self.assertEqual(set(AAPL_STATEMENTS), set(oe))
        for year, stmt in AAPL_STATEMENTS.items():
            self.assertEqual(stmt["owner_earnings"], oe[year])
        # FY2025: D&A < capex, so OE is not OCF − capex (reported FCF).
        self.assertEqual(oe[2025], AAPL_OCF[2025] - AAPL_DA[2025])
        self.assertNotEqual(oe[2025], AAPL_OCF[2025] - AAPL_CAPEX[2025])


if __name__ == "__main__":
    unittest.main()
