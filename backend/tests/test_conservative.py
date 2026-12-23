"""Screen cache vs seed (#60)."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from app.screen import load_snapshot


def _snap(built_at, ticker="CACHE"):
    return {
        "universe": "sp500",
        "rows": [{"ticker": ticker, "oe_yield": 0.01}],
        "built_at": built_at,
        "stale": False,
    }


class TestLoadSnapshotPrefersNewerSeed(unittest.TestCase):
    def test_stale_cache_loses_to_newer_seed(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache.json"
            seed = Path(tmp) / "seed.json"
            public = Path(tmp) / "public.json"
            cache.write_text(json.dumps(_snap("2026-01-01T00:00:00+00:00", "OLD")), encoding="utf-8")
            seed.write_text(json.dumps(_snap("2026-06-01T00:00:00+00:00", "SEED")), encoding="utf-8")
            public.write_text(json.dumps(_snap("2020-01-01T00:00:00+00:00", "PUBLIC")), encoding="utf-8")
            with (
                patch("app.screen.CACHE_PATH", cache),
                patch("app.screen.BACKEND_SEED_PATH", seed),
                patch("app.screen.PUBLIC_SEED_PATH", public),
            ):
                got = load_snapshot()
            assert got is not None
            self.assertEqual(got["rows"][0]["ticker"], "SEED")

    def test_cache_wins_when_built_at_is_at_least_the_seed(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache.json"
            seed = Path(tmp) / "seed.json"
            cache.write_text(json.dumps(_snap("2026-06-01T00:00:00+00:00", "CACHE")), encoding="utf-8")
            seed.write_text(json.dumps(_snap("2026-06-01T00:00:00+00:00", "SEED")), encoding="utf-8")
            with (
                patch("app.screen.CACHE_PATH", cache),
                patch("app.screen.BACKEND_SEED_PATH", seed),
                patch("app.screen.PUBLIC_SEED_PATH", Path(tmp) / "missing.json"),
            ):
                got = load_snapshot()
            assert got is not None
            self.assertEqual(got["rows"][0]["ticker"], "CACHE")

    def test_unparseable_cache_built_at_uses_the_seed(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp) / "cache.json"
            seed = Path(tmp) / "seed.json"
            cache.write_text(json.dumps(_snap("not-a-date", "CACHE")), encoding="utf-8")
            seed.write_text(json.dumps(_snap("2026-06-01T00:00:00+00:00", "SEED")), encoding="utf-8")
            with (
                patch("app.screen.CACHE_PATH", cache),
                patch("app.screen.BACKEND_SEED_PATH", seed),
                patch("app.screen.PUBLIC_SEED_PATH", Path(tmp) / "missing.json"),
            ):
                got = load_snapshot()
            assert got is not None
            self.assertEqual(got["rows"][0]["ticker"], "SEED")

    def test_public_seed_still_fills_in_when_cache_and_backend_seed_are_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            public = Path(tmp) / "public.json"
            public.write_text(json.dumps(_snap("2020-01-01T00:00:00+00:00", "PUBLIC")), encoding="utf-8")
            with (
                patch("app.screen.CACHE_PATH", Path(tmp) / "no-cache.json"),
                patch("app.screen.BACKEND_SEED_PATH", Path(tmp) / "no-seed.json"),
                patch("app.screen.PUBLIC_SEED_PATH", public),
            ):
                got = load_snapshot()
            assert got is not None
            self.assertEqual(got["rows"][0]["ticker"], "PUBLIC")
            self.assertTrue(got["stale"])
