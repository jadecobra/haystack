"""Docs must quote LOCKED_LABELS, match workflows and data files, and not revive dropped stack claims."""

import json
import os
import re
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from app.main import AnalysisResponse, PeerRow, app
from app.metrics import LOCKED_LABELS, SCHEMA_VERSION, groups_payload
from app.peer_metrics import ROW_KEYS

ROOT = Path(__file__).resolve().parents[2]
SPEC = (ROOT / "spec.md").read_text()
README = (ROOT / "README.md").read_text()
LOCKED_LABELS_TS = (ROOT / "frontend" / "lib" / "locked-labels.ts").read_text()
LOCKED_GROUPS_TS = (ROOT / "frontend" / "lib" / "locked-groups.ts").read_text()
METRICS_CATALOG_TS = (
    ROOT / "frontend" / "lib" / "metrics-catalog.ts"
).read_text()

BANNED_IN_SPEC = (
    "AWS Lambda",
    "ElastiCache",
    "API Gateway",
    "CloudFront",
    "ao start",
)
BANNED_IN_README = ("ao start", "AWS Lambda")

WORKFLOWS_DIR = ROOT / ".github" / "workflows"
FEATURES_DIR = ROOT / ".cursor" / "skills" / "verify-haystack" / "features"
LINKED_DOCS = (
    ROOT / "AGENTS.md",
    ROOT / "docs" / "CONTEXT.md",
    FEATURES_DIR / "README.md",
)
MARKDOWN_LINK = re.compile(r"\[[^\]]*\]\(<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\)")
URL_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def _ts_string_literals(text: str) -> list[str]:
    return re.findall(r'"([^"\\]*(?:\\.[^"\\]*)*)"', text)


def _workflow_name(text: str) -> str | None:
    for line in text.splitlines():
        if line.startswith("name:"):
            return line.split("name:", 1)[1].strip().strip("\"'")
    return None


def _relative_link_targets(doc: Path) -> list[Path]:
    targets: list[Path] = []
    for target in MARKDOWN_LINK.findall(doc.read_text(encoding="utf-8")):
        if target.startswith("#") or URL_SCHEME.match(target):
            continue
        targets.append(doc.parent / target.split("#", 1)[0])
    return targets


class TestDocsContract(unittest.TestCase):
    def test_spec_lists_every_locked_label(self):
        missing = [label for label in LOCKED_LABELS if label not in SPEC]
        self.assertEqual(missing, [])

    def test_spec_label_order_matches_contract(self):
        listed = [
            line[2:].strip()
            for line in SPEC.splitlines()
            if line.startswith("- ") and line[2:].strip() in LOCKED_LABELS
        ]
        self.assertEqual(listed, list(LOCKED_LABELS))

    def test_spec_omits_dropped_stack(self):
        hits = [phrase for phrase in BANNED_IN_SPEC if phrase in SPEC]
        self.assertEqual(hits, [])

    def test_readme_omits_dropped_stack(self):
        hits = [phrase for phrase in BANNED_IN_README if phrase in README]
        self.assertEqual(hits, [])

    def test_readme_does_not_fork_the_label_list(self):
        listed = [label for label in LOCKED_LABELS if label in README]
        self.assertEqual(
            listed,
            [],
            "README must not copy LOCKED_LABELS; point at contract instead",
        )

    def test_frontend_locked_labels_match_contract(self):
        listed = _ts_string_literals(LOCKED_LABELS_TS)
        self.assertEqual(listed, list(LOCKED_LABELS))

    def test_frontend_locked_groups_match_contract(self):
        literal = LOCKED_GROUPS_TS.split("LOCKED_GROUPS: readonly LockedGroup[] = ", 1)[1]
        listed = json.loads(literal.rsplit(";", 1)[0])
        self.assertEqual(listed, groups_payload())

    def test_metrics_catalog_labels_match_contract(self):
        listed = re.findall(r'label:\s*"([^"]+)"', METRICS_CATALOG_TS)
        self.assertEqual(listed, list(LOCKED_LABELS))

    def test_analysis_response_cik_is_optional(self):
        field = AnalysisResponse.model_fields["cik"]
        self.assertFalse(field.is_required())
        self.assertIsNone(field.default)

    def test_analyze_fixture_returns_cik_string(self):
        with mock.patch.dict(os.environ, {"HAYSTACK_PREFER_FIXTURE": "1"}):
            response = TestClient(app).get("/analyze/AAPL")
        self.assertEqual(response.status_code, 200)
        cik = response.json().get("cik")
        self.assertIsInstance(cik, str)
        self.assertTrue(cik)

    def test_main_red_issue_watches_real_workflows(self):
        actual_names: set[str] = set()
        scheduled: list[str] = []
        for wf_path in sorted([*WORKFLOWS_DIR.glob("*.yml"), *WORKFLOWS_DIR.glob("*.yaml")]):
            text = wf_path.read_text(encoding="utf-8")
            name = _workflow_name(text)
            if name is None:
                continue
            actual_names.add(name)
            if re.search(r"^\s+-\s*cron:", text, re.MULTILINE):
                scheduled.append(name)
        main_red_text = (WORKFLOWS_DIR / "main-red-issue.yml").read_text(encoding="utf-8")
        match = re.search(r"^\s*workflows:\s*\[([^\]]+)\]", main_red_text, re.MULTILINE)
        self.assertIsNotNone(match)
        watched = _ts_string_literals(match.group(1))
        missing = [name for name in watched if name not in actual_names]
        self.assertEqual(missing, [])
        self.assertTrue(scheduled)
        unwatched = [name for name in scheduled if name not in watched]
        self.assertEqual(unwatched, [], "scheduled workflows must be listed in main-red-issue.yml")
        self.assertIn("S&P 1500 GICS map refresh", watched)
        self.assertIn("US ICB taxonomy refresh", watched)

    def test_backend_data_files_are_read_and_cataloged(self):
        data_files = sorted(p.name for p in (ROOT / "backend" / "data").glob("*.json"))
        self.assertTrue(data_files)
        app_source = "\n".join(
            p.read_text(encoding="utf-8") for p in (ROOT / "backend" / "app").rglob("*.py")
        )
        context = (ROOT / "docs" / "CONTEXT.md").read_text(encoding="utf-8")
        unread = [
            name
            for name in data_files
            if not re.search(rf"(?<![\w-]){re.escape(name)}", app_source)
        ]
        uncataloged = [name for name in data_files if f"`{name}`" not in context]
        self.assertEqual(unread, [], "backend/data files must be referenced in backend/app")
        self.assertEqual(uncataloged, [], "backend/data files must be listed in docs/CONTEXT.md")

    def test_relative_markdown_links_resolve(self):
        targets = [(doc, target) for doc in LINKED_DOCS for target in _relative_link_targets(doc)]
        self.assertTrue(targets)
        broken = [
            f"{doc.relative_to(ROOT)} -> {target.relative_to(doc.parent)}"
            for doc, target in targets
            if not target.exists()
        ]
        self.assertEqual(broken, [])

    def test_verify_haystack_features_are_indexed(self):
        linked = {target.resolve() for target in _relative_link_targets(FEATURES_DIR / "README.md")}
        unlinked = sorted(
            p.name
            for p in FEATURES_DIR.glob("*.md")
            if p.name != "README.md" and p.resolve() not in linked
        )
        self.assertEqual(unlinked, [], "features/*.md must be linked in features/README.md")

    def test_peer_row_keys_match_pydantic_model(self):
        self.assertEqual(set(ROW_KEYS), set(PeerRow.model_fields) - {"current", "missing"})

    def test_verify_haystack_http_matches_schema_version_and_row_count(self):
        http_helper = (
            ROOT / ".cursor" / "skills" / "verify-haystack" / "helpers" / "http"
        ).read_text(encoding="utf-8")
        self.assertIn(f'"schema_version":"{SCHEMA_VERSION}"', http_helper)
        self.assertIn(f'"row_count":{len(LOCKED_LABELS)}', http_helper)
