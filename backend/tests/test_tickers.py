"""Shared ticker normalization and local CIK resolution (#162)."""

from __future__ import annotations

import unittest
from unittest import mock

from app import edgar
from app.tickers import ticker_candidates


class TestTickerCandidates(unittest.TestCase):
    def test_variants(self) -> None:
        self.assertEqual(ticker_candidates("aapl"), ["AAPL"])
        self.assertEqual(ticker_candidates(" brk.b "), ["BRK.B", "BRK-B", "BRK/B"])
        self.assertEqual(ticker_candidates("BRK-B"), ["BRK-B", "BRK.B", "BRK/B"])
        self.assertEqual(ticker_candidates("   "), [])


class TestResolveCikNormalization(unittest.TestCase):
    def test_dotted_ticker_resolves_from_local_map_without_edgartools(self) -> None:
        with (
            mock.patch(
                "app.edgar._load_ticker_map",
                return_value={"BRK-B": 1067983, "BF-B": 14693},
            ),
            mock.patch(
                "edgar.Company",
                side_effect=AssertionError("should not hit edgartools fallback"),
            ),
        ):
            self.assertEqual(edgar.resolve_cik("BRK.B"), "1067983")
            self.assertEqual(edgar.resolve_cik("bf.b"), "14693")
            self.assertEqual(edgar.resolve_cik("BRK/B"), "1067983")


if __name__ == "__main__":
    unittest.main()
