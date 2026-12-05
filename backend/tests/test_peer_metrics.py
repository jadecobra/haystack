"""Peer comparison rows for the ticker-page peers table (#56)."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app import peer_metrics


def _snap_row(ticker: str, **extra):
    row = {
        "ticker": ticker,
        "name": f"{ticker} Inc",
        "oe_yield": 0.05,
        "oe_per_share": 2.0,
        "oe_note": None,
        "price": 40.0,
        "fy": 2025,
        "price_as_of": "2025-01-02",
        "debt": 10.0,
        "debt_state": "positive",
        "payback_years": 20.0,
        "ni_to_equity": 0.15,
        "debt_to_equity": 0.5,
        "no_debt": False,
    }
    row.update(extra)
    return row


def _metric_row(ticker: str, **extra):
    return _snap_row(ticker, **extra)


class TargetsTests(unittest.TestCase):
    def test_excludes_sp500_includes_peers_and_subjects(self):
        cos = {
            "1": {"t": "AAPL", "n": "Apple", "s": 3571, "r": 400e9, "p": ["2", "3"]},
            "2": {"t": "CRWV", "n": "Coreweave", "s": 3571, "r": 2e9},
            "3": {"t": "GME", "n": "GameStop", "s": 5731, "r": 5e9},
            "4": {"t": "TINY", "n": "Tiny", "s": 3571, "r": 1e6, "p": ["2"]},
            "5": {"t": "LONELY", "n": "Lonely", "s": 1000, "r": 50e6},
        }
        data = {"companies": cos, "tickers": {c["t"]: k for k, c in cos.items()}}
        sp500 = {"AAPL"}
        got = peer_metrics.targets(data, sp500)
        # AAPL excluded (S&P). CRWV+GME appear as peers. TINY has p but
        # revenue below floor and is not in anyone's p → excluded. LONELY
        # has no p and is not a peer → excluded.
        self.assertEqual(got, ["CRWV", "GME"])

    def test_subject_with_peers_and_revenue_included(self):
        cos = {
            "1": {"t": "SUBJ", "n": "Subject", "s": 5651, "r": 50e6, "p": ["2"]},
            "2": {"t": "PEER", "n": "Peer", "s": 5651, "r": 80e6},
        }
        data = {"companies": cos}
        self.assertEqual(peer_metrics.targets(data, set()), ["PEER", "SUBJ"])


class BuildTests(unittest.TestCase):
    def test_fail_soft_skips_exceptions_and_exclusions(self):
        def facts(ticker: str):
            if ticker == "BAD":
                raise RuntimeError("boom")
            if ticker == "EMPTY":
                return [], {}, "1", "Empty Co"
            return (
                [2025],
                {
                    2025: {
                        "owner_earnings": 100.0,
                        "shares": 10.0,
                        "equity": 200.0,
                        "net_income": 50.0,
                        "debt": 0.0,
                        "debt_state": "zero",
                    }
                },
                "2",
                "Good Co",
            )

        def quote(ticker: str):
            if ticker == "NOPRICE":
                return None
            return {"price": 20.0, "as_of": "2025-01-02"}

        out = peer_metrics.build(
            ["GOOD", "BAD", "EMPTY", "NOPRICE"],
            fetch_facts=facts,
            fetch_quote=quote,
        )
        self.assertEqual(list(out["rows"]), ["GOOD"])
        self.assertEqual(out["rows"]["GOOD"]["ticker"], "GOOD")
        self.assertEqual(out["rows"]["GOOD"]["name"], "Good Co")
        self.assertIn("note", out)
        self.assertIn("generated", out)

    def test_chunk_checkpoint_resumes_without_refetching(self):
        import json
        import tempfile
        from pathlib import Path

        calls: list[str] = []
        chunks: list[int] = []

        def facts(ticker: str):
            calls.append(ticker)
            if ticker == "BAD":
                raise RuntimeError("boom")
            return (
                [2025],
                {
                    2025: {
                        "owner_earnings": 100.0,
                        "shares": 10.0,
                        "equity": 200.0,
                        "net_income": 50.0,
                        "debt": 0.0,
                        "debt_state": "zero",
                    }
                },
                "2",
                f"{ticker} Co",
            )

        def quote(_ticker: str):
            return {"price": 20.0, "as_of": "2025-01-02"}

        with tempfile.TemporaryDirectory() as tmp:
            ckpt = Path(tmp)
            first = peer_metrics.build(
                ["A", "B", "BAD", "C"],
                fetch_facts=facts,
                fetch_quote=quote,
                resume=True,
                chunk_size=2,
                ckpt_dir=ckpt,
                on_chunk=chunks.append,
            )
            self.assertEqual(calls, ["A", "B", "BAD", "C"])
            self.assertEqual(chunks, [2, 4])
            self.assertEqual(list(first["rows"]), ["A", "B", "C"])
            saved = json.loads((ckpt / "rows.json").read_text(encoding="utf-8"))
            self.assertTrue(saved["complete"])
            self.assertEqual(saved["done"], ["A", "B", "BAD", "C"])
            calls.clear()
            chunks.clear()
            second = peer_metrics.build(
                ["A", "B", "BAD", "C", "D"],
                fetch_facts=facts,
                fetch_quote=quote,
                resume=True,
                chunk_size=2,
                ckpt_dir=ckpt,
                on_chunk=chunks.append,
            )
            self.assertEqual(calls, ["D"])
            self.assertEqual(list(second["rows"]), ["A", "B", "C", "D"])
            self.assertEqual(chunks, [5])


class TableShapeTests(unittest.TestCase):
    def setUp(self):
        self.block = {
            "basis": "sic",
            "group": "Retail",
            "sub_industry": "Retail",
            "fallback": False,
            "total": 2,
            "peers": [
                {"ticker": "CRWV", "name": "Coreweave", "revenue": 2e9},
                {"ticker": "ZZZZ", "name": "Missing Co", "revenue": 1e9},
            ],
            "sic": 3571,
        }
        self.snapshot = {
            "rows": [_snap_row("AAPL", oe_yield=0.03), _snap_row("MSFT", oe_yield=0.04)]
        }
        self.metrics = {
            "rows": {
                "CRWV": _metric_row("CRWV", oe_yield=0.08, name="CoreWeave Inc"),
            }
        }
        self.sic_data = {
            "tickers": {"AAPL": "1"},
            "companies": {"1": {"t": "AAPL", "n": "Apple Inc", "s": 3571, "r": 400e9}},
        }

    def test_current_first_keys_and_flags(self):
        out = peer_metrics.with_rows(
            "AAPL",
            self.block,
            snapshot=self.snapshot,
            metrics=self.metrics,
            sic_data=self.sic_data,
        )
        tickers = [r["ticker"] for r in out["rows"]]
        self.assertEqual(tickers, ["AAPL", "CRWV", "ZZZZ"])
        self.assertEqual([r["current"] for r in out["rows"]], [True, False, False])
        copied = [k for k in peer_metrics.ROW_KEYS if not k.endswith(("_cons", "_basis", "_latest"))]
        for row in out["rows"]:
            for key in copied:
                self.assertIn(key, row)
        dash = out["rows"][2]
        for key in peer_metrics.ROW_KEYS:
            self.assertIn(key, dash)
            self.assertIn("current", row)
            self.assertIn("missing", row)

    def test_sp500_from_snapshot_non_sp_from_metrics(self):
        out = peer_metrics.with_rows(
            "AAPL",
            self.block,
            snapshot=self.snapshot,
            metrics=self.metrics,
            sic_data=self.sic_data,
        )
        aapl, crwv, zzzz = out["rows"]
        self.assertEqual(aapl["oe_yield"], 0.03)
        self.assertIsNone(aapl["missing"])
        self.assertEqual(crwv["oe_yield"], 0.08)
        self.assertEqual(crwv["name"], "CoreWeave Inc")
        self.assertIsNone(crwv["missing"])
        self.assertIsNone(zzzz["oe_yield"])
        self.assertIsNone(zzzz["fy"])
        self.assertEqual(zzzz["debt_state"], "unknown")
        self.assertEqual(zzzz["missing"], peer_metrics.MISSING_REASON)
        self.assertEqual(zzzz["name"], "Missing Co")

    def test_missing_never_dropped(self):
        out = peer_metrics.with_rows(
            "GME",
            {
                **self.block,
                "peers": [{"ticker": "NOSUCH", "name": "No Such"}],
            },
            snapshot={"rows": []},
            metrics={"rows": {}},
            sic_data={"tickers": {}, "companies": {}},
        )
        self.assertEqual(len(out["rows"]), 2)
        for row in out["rows"]:
            self.assertIsNone(row["oe_yield"])
            self.assertIsNone(row["payback_years"])
            self.assertIsNone(row["ni_margin"])
            self.assertIsNone(row["years"])
            self.assertIsNone(row["debt_to_equity"])
            self.assertIsNone(row["fy"])
            self.assertEqual(row["missing"], peer_metrics.MISSING_REASON)


class LoadCacheTests(unittest.TestCase):
    def test_load_empty_file_shape(self):
        peer_metrics.clear_load_cache()
        data = peer_metrics.load()
        self.assertIsInstance(data, dict)
        self.assertIn("rows", data)


class SnapshotSelectionTests(unittest.TestCase):
    def test_with_rows_prefers_sp1500_snapshot_and_falls_back_to_sp500(self):
        block = {
            "basis": "sic",
            "group": "Apparel",
            "sub_industry": "Apparel",
            "fallback": False,
            "total": 1,
            "peers": [{"ticker": "AAPL", "name": "Apple", "revenue": 400e9}],
            "sic": 2300,
        }
        sp1500_snap = {
            "universe": "sp1500",
            "rows": [_snap_row("COLM", oe_yield=0.07), _snap_row("AAPL", oe_yield=0.03)],
        }
        sp500_snap = {
            "universe": "sp500",
            "rows": [_snap_row("AAPL", oe_yield=0.03)],
        }
        with patch("app.screen.load_snapshot", side_effect=[sp1500_snap]):
            out = peer_metrics.with_rows(
                "COLM",
                block,
                metrics={"rows": {}},
                sic_data={"tickers": {}, "companies": {}},
            )
        self.assertEqual(out["rows"][0]["ticker"], "COLM")
        self.assertEqual(out["rows"][0]["oe_yield"], 0.07)
        self.assertIsNone(out["rows"][0]["missing"])

        with patch("app.screen.load_snapshot", side_effect=[None, sp500_snap]):
            fallback = peer_metrics.with_rows(
                "COLM",
                block,
                metrics={"rows": {}},
                sic_data={"tickers": {}, "companies": {}},
            )
        self.assertEqual(fallback["rows"][0]["missing"], peer_metrics.MISSING_REASON)
        self.assertEqual(fallback["rows"][1]["oe_yield"], 0.03)

    def test_excluded_screen_universe_follows_sp1500_snapshot_presence(self):
        with (
            patch("app.screen.load_snapshot", return_value=None),
            patch("app.screen.load_universe", return_value=["AAPL"]) as mock_univ,
        ):
            self.assertEqual(peer_metrics.excluded_screen_universe(), ["AAPL"])
            mock_univ.assert_called_once_with(universe="sp500")

        with (
            patch("app.screen.load_snapshot", return_value={"rows": [{"ticker": "COLM"}]}),
            patch("app.screen.load_universe", return_value=["AAPL", "COLM"]) as mock_univ,
        ):
            self.assertEqual(peer_metrics.excluded_screen_universe(), ["AAPL", "COLM"])
            mock_univ.assert_called_once_with(universe="sp1500")

    def test_main_uses_excluded_screen_universe(self):
        with tempfile.TemporaryDirectory() as tmp:
            sic_path = Path(tmp) / "sic.json"
            metrics_path = Path(tmp) / "metrics.json"
            sic_path.write_text(
                '{"companies": {"1": {"t": "COLM", "s": 2300, "r": 1e9, "p": ["2"]}, "2": {"t": "PEER", "s": 2300, "r": 1e9}}}',
                encoding="utf-8",
            )
            with (
                patch("app.peer_metrics.excluded_screen_universe", return_value=["COLM"]),
                patch("app.peer_metrics.build", return_value={"rows": {"PEER": _metric_row("PEER")}}) as mock_build,
            ):
                code = peer_metrics.main(
                    ["--dry-run", "--sic-path", str(sic_path), "--metrics-path", str(metrics_path)]
                )
        self.assertEqual(code, 0)
        mock_build.assert_called_once()
        self.assertEqual(mock_build.call_args.args[0], ["PEER"])


class FinancialParityTests(unittest.TestCase):
    def test_committed_peer_metrics_oe_basis_note_matches_financial_status(self):
        from app import classification

        peer_metrics.clear_load_cache()
        data = peer_metrics.load()
        rows = data.get("rows") or {}
        self.assertGreater(len(rows), 0)
        mismatches = []
        for ticker, row in rows.items():
            expected = (
                classification.OE_BASIS_FINANCIAL
                if classification.is_financial_company(ticker)
                else None
            )
            actual = row.get("oe_basis_note")
            if actual != expected:
                mismatches.append((ticker, actual, expected))
        self.assertEqual(mismatches, [])


if __name__ == "__main__":
    unittest.main()
