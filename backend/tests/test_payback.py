"""Payback years from price and owner earnings per share."""

import os
import unittest
from unittest import mock

from fastapi.testclient import TestClient

from app.main import app


class TestAnalyzePaybackContract(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)

    def test_fixture_aapl_payback(self):
        with mock.patch.dict(os.environ, {"HAYSTACK_PREFER_FIXTURE": "1"}):
            response = self.client.get("/analyze/AAPL")
        self.assertEqual(response.status_code, 200)
        body = response.json()
        payback = body["payback"]
        self.assertIsNotNone(payback)
        self.assertEqual(payback["price"], 100.0)
        self.assertGreater(payback["oe_per_share_latest"], 0)
        self.assertAlmostEqual(
            payback["years_at_latest"],
            round(100.0 / payback["oe_per_share_latest"], 1),
        )
        self.assertIsNotNone(payback["years_at_5y_avg"])
        self.assertAlmostEqual(payback["treasury_years"], round(1 / 0.0484, 1))
        self.assertTrue(payback["pays_back"])

    def test_fixture_aapl_payback_values(self):
        with mock.patch.dict(os.environ, {"HAYSTACK_PREFER_FIXTURE": "1"}):
            payback = self.client.get("/analyze/AAPL").json()["payback"]
        self.assertEqual(
            set(payback),
            {
                "price",
                "oe_per_share_latest",
                "oe_per_share_5y_avg",
                "years_at_latest",
                "years_at_5y_avg",
                "years_conservative",
                "conservative_basis",
                "treasury_years",
                "pays_back",
                "oe_avg_years",
            },
        )
        self.assertEqual(payback["years_conservative"], 15.4)
        self.assertEqual(payback["conservative_basis"], "5y avg")
        self.assertEqual(payback["oe_avg_years"], 5)
        self.assertAlmostEqual(payback["oe_per_share_latest"], 6.650, places=2)
        self.assertAlmostEqual(payback["oe_per_share_5y_avg"], 6.495, places=2)
        self.assertEqual(payback["years_at_latest"], 15.0)
        self.assertEqual(payback["years_at_5y_avg"], 15.4)
        self.assertEqual(payback["treasury_years"], 20.7)

    def test_fixture_negative_latest_oe_contract(self):
        from app import fixture

        latest = max(fixture.AAPL_STATEMENTS)
        patched = dict(fixture.AAPL_STATEMENTS[latest], owner_earnings=-1_000_000_000)
        with mock.patch.dict(os.environ, {"HAYSTACK_PREFER_FIXTURE": "1"}), mock.patch.dict(
            fixture.AAPL_STATEMENTS, {latest: patched}
        ):
            response = self.client.get("/analyze/AAPL")
        self.assertEqual(response.status_code, 200)
        payback = response.json()["payback"]
        self.assertFalse(payback["pays_back"])
        self.assertLess(payback["oe_per_share_latest"], 0)
        self.assertIsNone(payback["years_at_latest"])
        self.assertIsNone(payback["oe_per_share_5y_avg"])
        self.assertIsNone(payback["years_at_5y_avg"])
        self.assertIsNone(payback["oe_avg_years"])
        self.assertEqual(payback["price"], 100.0)

    def test_fixture_missing_year_contract(self):
        from app import fixture

        oldest = min(fixture.AAPL_STATEMENTS)
        patched = dict(fixture.AAPL_STATEMENTS[oldest], owner_earnings=None)
        with mock.patch.dict(os.environ, {"HAYSTACK_PREFER_FIXTURE": "1"}), mock.patch.dict(
            fixture.AAPL_STATEMENTS, {oldest: patched}
        ):
            response = self.client.get("/analyze/AAPL")
        self.assertEqual(response.status_code, 200)
        payback = response.json()["payback"]
        self.assertTrue(payback["pays_back"])
        self.assertEqual(payback["years_at_latest"], 15.0)
        self.assertEqual(payback["oe_avg_years"], 4)
        self.assertAlmostEqual(
            payback["years_at_5y_avg"],
            round(100.0 / payback["oe_per_share_5y_avg"], 1),
        )
