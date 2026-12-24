"""Precomputed peers (GICS -> ICB -> SIC) (#54, #89)."""

import unittest
from typing import Any

from app import sic_peers, us_taxonomy
from app.sources import _safe_peers


def _co(t, sic, rev=None):
    d = {"t": t, "n": f"{t} Inc", "s": sic}
    if rev is not None:
        d["r"], d["y"] = rev, 2025
    return d


def _m(t, sic, rev_m=None):
    return _co(t, sic, None if rev_m is None else rev_m * 1_000_000)


class RankTests(unittest.TestCase):
    def setUp(self):
        self.cos = {
            "1": _m("BIG", 7372, 900),
            "2": _m("MID", 7372, 500),
            "3": _m("SML", 7372, 100),
            "4": _m("NOREV", 7372),
            "5": _m("TINY", 7372, 50),
            "6": _m("LONE", 4911, 10),
            "7": _m("COUSIN", 4912, 30),
            "8": _m("COUSIN2", 4913, 70),
            "9": _m("SOLO", 1000, 5),
            "10": {"t": "NOSIC", "n": "x"},
        }
        for i in range(11, 21):
            self.cos[str(i)] = _m(f"S{i}", 7372, i)
        sic_peers.rank_peers(self.cos, constituents={})

    def test_same_sic_by_revenue_top8_excludes_self_and_no_revenue(self):
        p = self.cos["4"]["p"]
        self.assertEqual(self.cos["4"]["b"], "sic")
        self.assertEqual(len(p), sic_peers.MAX_PEERS)
        self.assertEqual(p[:4], ["1", "2", "3", "5"])
        self.assertNotIn("4", self.cos["1"]["p"])
        self.assertNotIn("1", self.cos["1"]["p"])

    def test_widens_to_3digit_group(self):
        self.assertEqual(self.cos["6"]["b"], "sic3")
        self.assertEqual(self.cos["6"]["p"], ["8", "7"])

    def test_blank_with_reason(self):
        self.assertNotIn("p", self.cos["9"])
        self.assertIn("$10M", self.cos["9"]["why"])
        self.assertIn("SIC", self.cos["10"]["why"])

    def test_revenue_floor_drops_small_and_missing(self):
        cos = {
            "1": _co("A", 3571, 50_000_000),
            "2": _co("B", 3571, 10_000_000),  # exactly at the floor: kept
            "3": _co("C", 3571, 9_999_999),  # below: dropped
            "4": _co("D", 3571),  # no revenue: dropped
            "5": _co("E", 3572, 20_000_000),
            "6": _co("F", 3571, 30_000_000),
        }
        sic_peers.rank_peers(cos, constituents={})
        # D sees A, F, B in 3571 (3 < 5 clear the floor): widens to 357x by revenue.
        self.assertEqual(cos["4"]["p"], ["1", "6", "5", "2"])
        self.assertEqual(cos["4"]["b"], "sic3")
        # A sees only F and B in 3571, widens too; C/D never appear.
        self.assertEqual(cos["1"]["b"], "sic3")
        self.assertEqual(cos["1"]["p"], ["6", "5", "2"])
        for co in cos.values():
            self.assertFalse({"3", "4"} & set(co.get("p") or []))

    def test_committed_map_respects_floor(self):
        data = sic_peers.load()
        cos = data["companies"]
        for co in cos.values():
            for c in co.get("p") or []:
                self.assertGreaterEqual(cos[c]["r"], sic_peers.MIN_REVENUE)


class WidenThresholdTests(unittest.TestCase):
    def test_five_same_sic_stays_four_widens(self):
        self.assertEqual(sic_peers.MIN_PEERS, 5)
        five = {str(i): _co(f"T{i}", 2834, (i + 1) * 20_000_000) for i in range(6)}
        five["99"] = _co("COUSIN", 2836, 9_000_000_000)
        sic_peers.rank_peers(five)
        self.assertEqual(five["0"]["b"], "sic")  # 5 others in 2834
        self.assertNotIn("99", five["0"]["p"])
        four = {str(i): _co(f"T{i}", 2834, (i + 1) * 20_000_000) for i in range(5)}
        four["98"] = _co("SMALL", 2834, 5_000_000)  # below floor: does not count
        four["99"] = _co("COUSIN", 2836, 9_000_000_000)
        sic_peers.rank_peers(four)
        self.assertEqual(four["0"]["b"], "sic3")  # only 4 others clear the floor
        self.assertEqual(four["0"]["p"][0], "99")
        self.assertNotIn("98", four["0"]["p"])


class LatestRevenueTests(unittest.TestCase):
    def test_newest_year_wins_max_tag(self):
        frames: dict[int, dict[str, list[dict[str, Any]]]] = {
            2025: {
                "Revenues": [{"cik": 1, "val": 10, "end": "2025-12-31"}],
                "SalesRevenueNet": [{"cik": 1, "val": 12, "end": "2025-12-31"}],
            },
            2024: {
                "Revenues": [
                    {"cik": 1, "val": 99},
                    {"cik": 2, "val": 7, "end": "2024-06-30"},
                ]
            },
        }
        out = sic_peers.latest_revenue(frames)
        self.assertEqual(out[1], (12.0, 2025, "2025-12-31"))
        self.assertEqual(out[2], (7.0, 2024, "2024-06-30"))


class RuntimeTests(unittest.TestCase):
    def test_lookup_and_block(self):
        cos = {
            "1": _co("AAA", 5651, 9e9),
            "2": _co("BBB", 5651, 5e9),
            "3": _co("CCC", 5651, 1e9),
            "4": _co("DDD", 5651),
            "5": _co("EEE", 5651, 9e6),  # below the floor
            "6": _co("FFF", 5652, 2e9),  # 3-digit cousin
        }
        sic_peers.rank_peers(cos, constituents={})
        data = {
            "tickers": {"DDD": "4", "DDD-P": "4"},
            "companies": cos,
            "sics": {"5651": "Retail-Family Clothing Stores"},
        }
        b = sic_peers.sic_peers_for("ddd.p", data)
        assert b is not None
        self.assertEqual(b["basis"], "sic3")  # 3 same-SIC peers < MIN_PEERS (5)
        self.assertEqual(b["group"], "SIC 565x")
        self.assertEqual(b["sub_industry"], "Retail-Family Clothing Stores")
        self.assertEqual(
            [p["ticker"] for p in b["peers"]], ["AAA", "BBB", "FFF", "CCC"]
        )
        self.assertEqual(b["peers"][0]["revenue"], 9e9)
        self.assertIsNone(sic_peers.sic_peers_for("ZZZZ", data))

    def test_committed_map_every_ticker_including_sp500(self):
        b = _safe_peers("CRWV")
        self.assertIsNotNone(b, "CRWV")
        assert b is not None
        self.assertIn(b["basis"], ("icb", "icb_sector"))
        self.assertGreaterEqual(len(b["peers"]), 1)
        self.assertLessEqual(len(b["peers"]), sic_peers.MAX_PEERS)
        for t in ("LULU", "AAPL", "JPM", "BRK.B", "GME"):
            block = _safe_peers(t)
            assert block is not None
            self.assertEqual(block["basis"], "gics", t)

    def test_no_network_at_lookup(self):
        from app import edgar

        orig = edgar._http_get_json
        edgar._http_get_json = lambda *a, **k: (_ for _ in ()).throw(
            AssertionError("SEC fetched")
        )
        try:
            self.assertIsNotNone(_safe_peers("GME"))
        finally:
            edgar._http_get_json = orig


if __name__ == "__main__":
    unittest.main()


class UserAgentTests(unittest.TestCase):
    def test_default_is_sec_compliant_and_blank_env_ignored(self):
        import os
        import re

        from app import edgar

        saved = {
            k: os.environ.pop(k, None)
            for k in ("HAYSTACK_SEC_USER_AGENT", "EDGAR_IDENTITY")
        }
        try:
            os.environ["HAYSTACK_SEC_USER_AGENT"] = (
                ""  # unset GitHub secret expands to ""
            )
            ua = edgar.sec_user_agent()
            self.assertEqual(ua, edgar.DEFAULT_SEC_USER_AGENT)
            self.assertRegex(ua, r"^\S.* [^@\s]+@[^@\s]+\.[a-z]{2,}$")
            self.assertNotIn(".local", ua)
            self.assertIsNotNone(re.match(r"[A-Za-z]", ua))
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None)
                if v is not None:
                    os.environ[k] = v


class ApiContractTests(unittest.TestCase):
    def test_fixture_aapl_peers_shape(self):
        import os
        from unittest import mock

        from fastapi.testclient import TestClient

        from app.main import app

        with mock.patch.dict(os.environ, {"HAYSTACK_PREFER_FIXTURE": "1"}):
            r = TestClient(app).get("/analyze/AAPL")
        self.assertEqual(r.status_code, 200)
        p = r.json()["peers"]
        self.assertEqual(p["basis"], "gics")
        self.assertEqual(p["sic"], 3571)
        self.assertEqual(p["total"], len(p["peers"]))
        self.assertNotIn("AAPL", [x["ticker"] for x in p["peers"]])
        self.assertTrue(all(x["revenue"] >= sic_peers.MIN_REVENUE for x in p["peers"]))


def _entry(t, sector, industry):
    return us_taxonomy.TaxonomyEntry(
        ticker=t, sector=sector, industry=industry, raw_sector=sector
    )


class IcbRankTests(unittest.TestCase):
    def test_same_icb_industry_by_revenue_excludes_self_and_caps_at_max_peers(self):
        cos = {
            str(i): _co(f"SW{i}", 7372, (i + 1) * 100_000_000)
            for i in range(12)
        }
        cos["99"] = _co("OTHER_IND", 7372, 99_000_000_000)
        cos["98"] = _co("LOW_REV", 7372, 5_000_000)
        tax = {
            f"SW{i}": _entry(f"SW{i}", "Information Technology", "Computer Software")
            for i in range(12)
        }
        tax["OTHER_IND"] = _entry("OTHER_IND", "Information Technology", "Semiconductors")
        tax["LOW_REV"] = _entry("LOW_REV", "Information Technology", "Computer Software")

        sic_peers.rank_peers(cos, taxonomy=tax)

        self.assertEqual(cos["0"]["b"], "icb")
        self.assertEqual(len(cos["0"]["p"]), sic_peers.MAX_PEERS)
        self.assertEqual(cos["0"]["p"], [str(i) for i in range(11, 1, -1)])
        self.assertNotIn("0", cos["0"]["p"])
        self.assertNotIn("99", cos["0"]["p"])
        self.assertNotIn("98", cos["0"]["p"])

    def test_widens_to_normalized_icb_sector_when_fewer_than_min_peers(self):
        cos = {
            "1": _co("A1", 7372, 50_000_000),
            "2": _co("A2", 7372, 40_000_000),
            "3": _co("A3", 7372, 30_000_000),
            "4": _co("B1", 3674, 90_000_000),
        }
        tax = {
            "A1": _entry("A1", "Information Technology", "Niche Software"),
            "A2": _entry("A2", "Information Technology", "Niche Software"),
            "A3": _entry("A3", "Information Technology", "Niche Software"),
            "B1": _entry("B1", "Information Technology", "Semiconductors"),
        }
        sic_peers.rank_peers(cos, taxonomy=tax)
        self.assertEqual(cos["1"]["b"], "icb_sector")
        self.assertEqual(cos["1"]["p"], ["4", "2", "3"])

        data = {
            "tickers": {"A1": "1"},
            "companies": cos,
            "sics": {"7372": "Prepackaged Software"},
        }
        block = sic_peers.sic_peers_for("A1", data, taxonomy=tax)
        assert block is not None
        self.assertEqual(block["basis"], "icb_sector")
        self.assertEqual(block["group"], "Information Technology")
        self.assertEqual(block["sub_industry"], "Niche Software")
        self.assertTrue(block["fallback"])
        self.assertEqual(block["sic"], 7372)
        self.assertEqual([x["ticker"] for x in block["peers"]], ["B1", "A2", "A3"])

    def test_miscellaneous_sector_does_not_widen_and_falls_back_to_sic_or_why(self):
        cos = {
            "1": _co("M1", 5999, 20_000_000),
            "2": _co("M2", 5999, 30_000_000),
            "3": _co("M_OTHER", 1000, 900_000_000),
            "4": _co("M_NOSIC", None, 20_000_000),
        }
        del cos["4"]["s"]
        tax = {
            "M1": _entry("M1", "Miscellaneous", "Misc Retail A"),
            "M2": _entry("M2", "Miscellaneous", "Misc Retail B"),
            "M_OTHER": _entry("M_OTHER", "Miscellaneous", "Misc Mining"),
            "M_NOSIC": _entry("M_NOSIC", "Miscellaneous", "Misc Solo"),
        }
        sic_peers.rank_peers(cos, taxonomy=tax)

        self.assertEqual(cos["1"]["b"], "sic")
        self.assertEqual(cos["1"]["p"], ["2"])
        self.assertNotIn("3", cos["1"]["p"])
        self.assertNotIn("p", cos["4"])
        self.assertIn("$10M", cos["4"]["why"])

    def test_absent_from_taxonomy_falls_back_to_sic_and_sees_icb_peers_by_sic(self):
        cos = {
            "1": _co("NOICB", 3571, 20_000_000),
            "2": _co("HASICB", 3571, 90_000_000),
        }
        tax = {
            "HASICB": _entry("HASICB", "Information Technology", "Computer Manufacturing"),
        }
        sic_peers.rank_peers(cos, taxonomy=tax)
        self.assertEqual(cos["1"]["b"], "sic")
        self.assertEqual(cos["1"]["p"], ["2"])

    def test_sic_peers_for_icb_exact_match_fields(self):
        cos = {
            str(i): _co(f"P{i}", 7372, (i + 1) * 10_000_000)
            for i in range(6)
        }
        tax = {
            f"P{i}": _entry(f"P{i}", "Information Technology", "Computer Software")
            for i in range(6)
        }
        sic_peers.rank_peers(cos, taxonomy=tax)
        data = {
            "tickers": {"P0": "0"},
            "companies": cos,
            "sics": {"7372": "Prepackaged Software"},
        }
        block = sic_peers.sic_peers_for("P0", data, taxonomy=tax)
        assert block is not None
        self.assertEqual(block["basis"], "icb")
        self.assertEqual(block["group"], "Computer Software")
        self.assertEqual(block["sub_industry"], "Computer Software")
        self.assertFalse(block["fallback"])
        self.assertEqual(block["sic"], 7372)
        self.assertEqual(len(block["peers"]), 5)

    def test_sic_peers_for_icb_falls_back_to_sic_when_taxonomy_unavailable(self):
        cos = {
            "1": _co("CRWV", 7372, 100_000_000),
            "2": _co("PEER1", 7372, 200_000_000),
        }
        cos["1"]["p"] = ["2"]
        cos["1"]["b"] = "icb"
        data = {
            "tickers": {"CRWV": "1"},
            "companies": cos,
            "sics": {"7372": "Prepackaged Software"},
        }
        with unittest.mock.patch(
            "app.us_taxonomy.lookup_taxonomy",
            side_effect=OSError("missing taxonomy"),
        ):
            block = sic_peers.sic_peers_for("CRWV", data)
        self.assertIsNotNone(block)
        assert block is not None
        self.assertEqual(block["basis"], "sic")
        self.assertEqual(block["group"], "Prepackaged Software")
        self.assertEqual(block["sub_industry"], "Prepackaged Software")
        self.assertFalse(block["fallback"])


class GicsAndNullSicTests(unittest.TestCase):
    def test_sp1500_gics_ranking_within_sp1500_and_sector_widen(self):
        from app import sp1500_map

        cos = {
            "1": _co("G1", 7372, 900_000_000),
            "2": _co("G2", 7372, 800_000_000),
            "3": _co("G3", 7372, 700_000_000),
            "4": _co("GSEC", 3571, 600_000_000),
            "5": _co("NONSP", 7372, 999_000_000),
        }
        cons = {
            "G1": sp1500_map.Constituent("G1", "sp500", "Information Technology", "Systems Software"),
            "G2": sp1500_map.Constituent("G2", "sp500", "Information Technology", "Systems Software"),
            "G3": sp1500_map.Constituent("G3", "sp400", "Information Technology", "Systems Software"),
            "GSEC": sp1500_map.Constituent("GSEC", "sp600", "Information Technology", "Hardware"),
        }
        tax = {
            "NONSP": _entry("NONSP", "Information Technology", "Systems Software"),
        }
        sic_peers.rank_peers(cos, taxonomy=tax, constituents=cons)

        self.assertEqual(cos["1"]["b"], "gics")
        self.assertEqual(cos["1"]["p"], ["2", "3", "4"])
        self.assertNotIn("5", cos["1"]["p"])

        data = {"tickers": {"G1": "1"}, "companies": cos, "sics": {}}
        block = sic_peers.sic_peers_for("G1", data, taxonomy=tax, constituents=cons)
        self.assertIsNotNone(block)
        assert block is not None
        self.assertEqual(block["basis"], "gics")
        self.assertEqual(block["group"], "Information Technology")
        self.assertEqual(block["sub_industry"], "Systems Software")
        self.assertTrue(block["fallback"])
        self.assertEqual([p["ticker"] for p in block["peers"]], ["G2", "G3", "GSEC"])

    def test_sic_peers_for_returns_none_when_taxonomy_and_sic_missing(self):
        cos = {
            "1": {"t": "NOSIC", "n": "No Sic Inc"},
            "2": {"t": "NOICB", "n": "No Icb Inc", "b": "icb", "p": ["1"]},
        }
        data = {"tickers": {"NOSIC": "1", "NOICB": "2"}, "companies": cos, "sics": {}}
        self.assertIsNone(sic_peers.sic_peers_for("NOSIC", data, taxonomy={}))
        self.assertIsNone(sic_peers.sic_peers_for("NOICB", data, taxonomy={}))

    def test_every_sp1500_name_badge_taxonomy_matches_peers_basis(self):
        from app import classification, sp1500_map

        data = sic_peers.load()
        constituents = sp1500_map.load_constituents()
        mismatches = []
        for ticker in constituents:
            cls = classification.classify(ticker)
            peers = sic_peers.sic_peers_for(ticker, data)
            if cls is not None and peers is not None and cls["scheme"] != peers["basis"]:
                mismatches.append((ticker, cls["scheme"], peers["basis"]))
        self.assertEqual(mismatches, [])

    def test_build_prefers_sp1500_ticker_over_earlier_preferred_ticker_for_same_cik(self):
        from app import sp1500_map

        cons = {
            "TDS": sp1500_map.Constituent(
                "TDS",
                "sp600",
                "Communication Services",
                "Integrated Telecommunication Services",
            ),
            "VZ": sp1500_map.Constituent(
                "VZ",
                "sp500",
                "Communication Services",
                "Integrated Telecommunication Services",
            ),
        }
        tax = {
            "ICBCO": _entry("ICBCO", "Technology", "Software"),
        }
        tickers_payload = {
            "fields": ["cik", "name", "ticker", "exchange"],
            "data": [
                [1051512, "TELEPHONE & DATA SYSTEMS INC /DE/", "TDSPRV", "NYSE"],
                [1051512, "TELEPHONE & DATA SYSTEMS INC /DE/", "TDS", "NYSE"],
                [732712, "VERIZON COMMUNICATIONS INC", "VZ", "NYSE"],
                [9999999, "ICB CORP", "ICBCOW", "NASDAQ"],
                [9999999, "ICB CORP", "ICBCO", "NASDAQ"],
            ],
        }
        submissions = {
            1051512: {"sic": "4813", "sicDescription": "TELEPHONE COMMUNICATIONS"},
            732712: {"sic": "4813", "sicDescription": "TELEPHONE COMMUNICATIONS"},
            9999999: {"sic": "7372", "sicDescription": "PREPACKAGED SOFTWARE"},
        }
        frames: dict[int, dict[str, list[dict[str, Any]]]] = {
            2025: {
                "Revenues": [
                    {"cik": 1051512, "val": 1_228_207_000, "end": "2025-12-31"},
                    {"cik": 732712, "val": 138_191_000_000, "end": "2025-12-31"},
                    {"cik": 9999999, "val": 50_000_000, "end": "2025-12-31"},
                ]
            }
        }

        def fake_fetch(url: str):
            if url == sic_peers.TICKERS_URL:
                return tickers_payload
            if "frames/" in url:
                for y, tags in frames.items():
                    for tag, rows in tags.items():
                        if url == sic_peers.FRAMES_URL.format(tag=tag, year=y):
                            return {"data": rows}
                return {"data": []}
            for cik, payload in submissions.items():
                if f"CIK{cik:010d}.json" in url:
                    return payload
            raise AssertionError(f"unexpected url {url}")

        built = sic_peers.build(
            fetch_json=fake_fetch,
            years=(2025,),
            taxonomy=tax,
            constituents=cons,
        )
        self.assertEqual(built["companies"]["1051512"]["t"], "TDS")
        self.assertEqual(built["companies"]["1051512"]["b"], "gics")
        self.assertEqual(built["companies"]["9999999"]["t"], "ICBCO")
        self.assertEqual(built["tickers"]["TDSPRV"], "1051512")
        self.assertEqual(built["tickers"]["TDS"], "1051512")

        block = sic_peers.sic_peers_for(
            "TDS", built, taxonomy=tax, constituents=cons
        )
        self.assertIsNotNone(block)
        assert block is not None
        self.assertEqual(block["basis"], "gics")
        self.assertEqual([p["ticker"] for p in block["peers"]], ["VZ"])


class SecDiskCacheTests(unittest.TestCase):
    def test_submissions_and_frames_round_trip_without_a_second_fetch(self):
        import json
        import tempfile

        calls: list[str] = []

        def fetch(url: str):
            calls.append(url)
            return {"url": url, "sic": "7372"}

        sub = sic_peers.SUBMISSIONS_URL.format(cik=320193)
        frame = sic_peers.FRAMES_URL.format(tag="Revenues", year=2025)
        other = sic_peers.TICKERS_URL
        with tempfile.TemporaryDirectory() as tmp:
            cached = sic_peers.disk_cached_fetch(fetch, sic_peers.Path(tmp))
            self.assertEqual(cached(sub)["sic"], "7372")
            self.assertEqual(cached(frame)["url"], frame)
            self.assertEqual(cached(other)["url"], other)
            self.assertEqual(cached(other)["url"], other)
            self.assertEqual(cached(sub)["sic"], "7372")
            self.assertEqual(cached(frame)["url"], frame)
            self.assertEqual(calls, [sub, frame, other, other])
            written = json.loads(
                (sic_peers.Path(tmp) / "submissions" / "CIK0000320193.json").read_text()
            )
            self.assertEqual(written["sic"], "7372")
            self.assertTrue(
                (sic_peers.Path(tmp) / "frames" / "Revenues-CY2025.json").is_file()
            )

    def test_corrupt_cache_refetches(self):
        import tempfile

        calls: list[str] = []

        def fetch(url: str):
            calls.append(url)
            return {"ok": True}

        sub = sic_peers.SUBMISSIONS_URL.format(cik=1)
        with tempfile.TemporaryDirectory() as tmp:
            path = sic_peers.Path(tmp) / "submissions" / "CIK0000000001.json"
            path.parent.mkdir()
            path.write_text("not-json", encoding="utf-8")
            cached = sic_peers.disk_cached_fetch(fetch, sic_peers.Path(tmp))
            self.assertEqual(cached(sub), {"ok": True})
            self.assertEqual(calls, [sub])
