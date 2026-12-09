"""Frontend TypeScript copies of backend schemas must not drift (#163)."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from app import sp1500_map
from app.main import PeerRow
from app.metrics import LOCKED_GROUPS
from app.us_taxonomy import ICB_SECTOR_TO_GICS

ROOT = Path(__file__).resolve().parents[2]
FRONTEND_LIB = ROOT / "frontend" / "lib"
SECTOR_TABLE_TS = (FRONTEND_LIB / "sectorTable.ts").read_text(encoding="utf-8")
PEERS_COPY_TS = (FRONTEND_LIB / "peersCopy.ts").read_text(encoding="utf-8")
METRICS_CATALOG_TS = (FRONTEND_LIB / "metrics-catalog.ts").read_text(encoding="utf-8")
SCREEN_SNAPSHOT = ROOT / "backend" / "data" / "sp1500-oe-yield.json"

PEER_ROW_ONLY_FIELDS = frozenset({"debt"})
SCREEN_ROW_ONLY_FIELDS = frozenset({"sector", "sub_industry", "index", "sic"})


def _ts_block(text: str, pattern: str) -> str:
    match = re.search(pattern, text, re.DOTALL | re.MULTILINE)
    if match is None:
        raise AssertionError(f"pattern not found in TypeScript source: {pattern}")
    return match.group(1)


def _ts_type_fields(text: str, name: str) -> set[str]:
    body = _ts_block(text, rf"^export type {name} = \{{\n(.*?)^\}};")
    return set(re.findall(r"^  (\w+)\??:", body, re.MULTILINE))


def _ts_const_strings(text: str, name: str) -> list[str]:
    body = _ts_block(text, rf"^export const {name} = \[(.*?)\] as const;")
    return re.findall(r'"([^"]+)"', body)


class TestSectorRowParity(unittest.TestCase):
    def test_sector_row_matches_peer_row(self):
        backend = set(PeerRow.model_fields)
        frontend = _ts_type_fields(SECTOR_TABLE_TS, "SectorRow")
        self.assertEqual(backend - frontend, PEER_ROW_ONLY_FIELDS)
        self.assertEqual(frontend - backend, SCREEN_ROW_ONLY_FIELDS)

    def test_frontend_peer_row_aliases_sector_row(self):
        self.assertIn("export type PeerRow = SectorRow;", PEERS_COPY_TS)

    def test_screen_only_fields_ship_in_snapshot_rows(self):
        rows = json.loads(SCREEN_SNAPSHOT.read_text(encoding="utf-8"))["rows"]
        keys = set().union(*(row.keys() for row in rows))
        self.assertLessEqual(SCREEN_ROW_ONLY_FIELDS, keys)


class TestGicsSectorsParity(unittest.TestCase):
    def test_gics_sectors_match_sp1500_map(self):
        constituents = sp1500_map.load_constituents(sp1500_map.DATA_PATH)
        mapped = sorted({c.sector for c in constituents.values()})
        self.assertEqual(_ts_const_strings(SECTOR_TABLE_TS, "GICS_SECTORS"), mapped)

    def test_icb_normalization_targets_gics_sectors(self):
        self.assertEqual(
            set(ICB_SECTOR_TO_GICS.values()),
            set(_ts_const_strings(SECTOR_TABLE_TS, "GICS_SECTORS")),
        )


class TestLockedGroupsParity(unittest.TestCase):
    def test_metrics_catalog_follows_locked_groups(self):
        catalog = re.findall(r'label:\s*"([^"]+)"', METRICS_CATALOG_TS)
        start = 0
        for group in LOCKED_GROUPS:
            end = start + len(group["labels"])
            with self.subTest(group=group["id"]):
                self.assertEqual(catalog[start:end], group["labels"])
            start = end
        self.assertEqual(catalog[start:], [])

    def test_locked_groups_are_disjoint(self):
        ids = [group["id"] for group in LOCKED_GROUPS]
        self.assertEqual(len(ids), len(set(ids)))
        labels = [label for group in LOCKED_GROUPS for label in group["labels"]]
        self.assertEqual(len(labels), len(set(labels)))
