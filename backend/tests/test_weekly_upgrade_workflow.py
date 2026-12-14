"""Tests for issue #302 workflow contracts and GitHub Actions ref upgrader."""

from __future__ import annotations

import importlib.util
import re
import tempfile
import unittest
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS_DIR = ROOT / ".github" / "workflows"
DEPENDABOT_PATH = ROOT / ".github" / "dependabot.yml"
AUTO_MERGE_PATH = WORKFLOWS_DIR / "dependabot-auto-merge.yml"
WEEKLY_UPGRADE_PATH = WORKFLOWS_DIR / "weekly-upgrade.yml"
UPGRADER_PATH = ROOT / "scripts" / "upgrade_workflow_actions.py"


def _load_upgrader() -> ModuleType:
    spec = importlib.util.spec_from_file_location("upgrade_workflow_actions", UPGRADER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class _FakeActionRefClient:
    def __init__(
        self,
        releases: dict[str, str | None],
        tags: set[tuple[str, str]] | None = None,
        commits: dict[tuple[str, str], str] | None = None,
    ) -> None:
        self._releases = releases
        self._tags = tags or set()
        self._commits = commits or {}

    def latest_release(self, repo: str) -> str | None:
        return self._releases.get(repo)

    def tag_exists(self, repo: str, tag: str) -> bool:
        return (repo, tag) in self._tags

    def commit_sha(self, repo: str, tag: str) -> str:
        return self._commits[(repo, tag)]


class TestWeeklyUpgradeWorkflowContracts(unittest.TestCase):
    def test_dependabot_auto_merge_deleted_and_not_referenced(self) -> None:
        self.assertFalse(AUTO_MERGE_PATH.exists())
        dependabot_text = DEPENDABOT_PATH.read_text(encoding="utf-8")
        self.assertNotIn("dependabot-auto-merge", dependabot_text)
        self.assertIsNone(re.search(r"auto-?merg", dependabot_text, re.IGNORECASE))
        self.assertEqual(len(re.findall(r"^\s*-\s*package-ecosystem:", dependabot_text, re.MULTILINE)), 4)

    def test_weekly_upgrade_opens_pr_without_merging(self) -> None:
        text = WEEKLY_UPGRADE_PATH.read_text(encoding="utf-8")
        self.assertNotIn("gh pr merge", text)
        self.assertNotIn("merge --auto", text)
        self.assertIn("Merges only after an architect review at the head sha.", text)
        self.assertIn("!typescript", text)
        self.assertIn("python3 scripts/upgrade_workflow_actions.py .github/workflows", text)
        self.assertIn(".github/workflows/*.yml", text)
        self.assertRegex(text, r"(?m)^permissions:\s*\n\s*contents:\s*read\s*$")
        self.assertNotIn("peter-evans/create-pull-request", text)
        self.assertNotIn("secrets.GITHUB_TOKEN", text)


class TestUpgradeWorkflowActions(unittest.TestCase):
    upgrader: ModuleType

    @classmethod
    def setUpClass(cls) -> None:
        cls.upgrader = _load_upgrader()

    def test_upgrades_major_minor_and_exact_tags(self) -> None:
        client = _FakeActionRefClient(
            releases={
                "actions/checkout": "v7.0.1",
                "actions/setup-node": "v7.2.0",
                "foo/no-major": "v8.1.0",
                "bar/minor": "v1.3.4",
                "baz/minor-fallback": "v2.4.1",
                "astral-sh/setup-uv": "v10.4.2",
            },
            tags={
                ("actions/checkout", "v7"),
                ("actions/setup-node", "v7"),
                ("bar/minor", "v1.3"),
            },
        )
        source = (
            "steps:\n"
            "  - uses: actions/checkout@v6\n"
            "  - uses: actions/setup-node@v7\n"
            "  - uses: foo/no-major@v7\n"
            "  - uses: bar/minor@v1.2\n"
            "  - uses: baz/minor-fallback@v2.3\n"
            "  - uses: astral-sh/setup-uv@v10.4.0\n"
        )
        expected = (
            "steps:\n"
            "  - uses: actions/checkout@v7\n"
            "  - uses: actions/setup-node@v7\n"
            "  - uses: foo/no-major@v8.1.0\n"
            "  - uses: bar/minor@v1.3\n"
            "  - uses: baz/minor-fallback@v2.4.1\n"
            "  - uses: astral-sh/setup-uv@v10.4.2\n"
        )
        self.assertEqual(self.upgrader.upgrade_workflow_text(source, client), expected)

    def test_upgrades_subpaths_quotes_and_sha_pins_while_skipping_non_repo_refs(self) -> None:
        old_sha = "a" * 40
        new_sha = "b" * 40
        client = _FakeActionRefClient(
            releases={
                "actions/cache": "v6.1.0",
                "actions/checkout": "v7.0.1",
                "missing/action": None,
            },
            tags={("actions/cache", "v6"), ("actions/checkout", "v7")},
            commits={("actions/checkout", "v7.0.1"): new_sha},
        )
        source = (
            "steps:\n"
            "  - uses: actions/cache/restore@v5\n"
            "  - uses: actions/cache/save@v5\n"
            '  - uses: "actions/checkout@v6"\n'
            f"  - uses: actions/checkout@{old_sha} # v6.0.0\n"
            f"  - uses: actions/checkout@{old_sha} # v6\n"
            f"  - uses: actions/checkout@{old_sha} # pinned checkout\n"
            f"  - uses: actions/checkout@{old_sha}\n"
            "  - uses: ./.github/actions/resources\n"
            "  - uses: docker://alpine:3.18\n"
            "  # - uses: actions/checkout@v5\n"
            "  - uses: missing/action@v1\n"
        )
        expected = (
            "steps:\n"
            "  - uses: actions/cache/restore@v6\n"
            "  - uses: actions/cache/save@v6\n"
            '  - uses: "actions/checkout@v7"\n'
            f"  - uses: actions/checkout@{new_sha} # v7.0.1\n"
            f"  - uses: actions/checkout@{new_sha} # v7\n"
            f"  - uses: actions/checkout@{new_sha} # pinned checkout\n"
            f"  - uses: actions/checkout@{new_sha}\n"
            "  - uses: ./.github/actions/resources\n"
            "  - uses: docker://alpine:3.18\n"
            "  # - uses: actions/checkout@v5\n"
            "  - uses: missing/action@v1\n"
        )
        self.assertEqual(self.upgrader.upgrade_workflow_text(source, client), expected)

    def test_upgrade_workflows_rewrites_only_changed_yml_files(self) -> None:
        client = _FakeActionRefClient(
            releases={"actions/checkout": "v7.0.1"},
            tags={("actions/checkout", "v7")},
        )
        with tempfile.TemporaryDirectory() as tmp:
            wf_dir = Path(tmp)
            unchanged = wf_dir / "a.yml"
            changed = wf_dir / "b.yml"
            unchanged.write_text("steps:\n  - uses: actions/checkout@v7\n", encoding="utf-8")
            changed.write_text("steps:\n  - uses: actions/checkout@v6\n", encoding="utf-8")

            modified = self.upgrader.upgrade_workflows(wf_dir, client)
            self.assertEqual(modified, [changed])
            self.assertEqual(unchanged.read_text(encoding="utf-8"), "steps:\n  - uses: actions/checkout@v7\n")
            self.assertEqual(changed.read_text(encoding="utf-8"), "steps:\n  - uses: actions/checkout@v7\n")
