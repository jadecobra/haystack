"""Tests for GitHub issue/PR templates, pr-issue skill parity, and local gh wrapper."""

from __future__ import annotations

import importlib.util
import os
import re
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parents[2]
CHECKER_PATH = ROOT / "scripts" / "gh_template_check.py"
WRAPPER_PATH = ROOT / "scripts" / "bin" / "gh"
ISSUE_TEMPLATE_PATH = ROOT / ".github" / "ISSUE_TEMPLATE" / "issue.md"
PR_TEMPLATE_PATH = ROOT / ".github" / "pull_request_template.md"
SKILL_PATH = ROOT / ".agents" / "skills" / "pr-issue" / "SKILL.md"


def _load_checker() -> ModuleType:
    spec = importlib.util.spec_from_file_location("gh_template_check", CHECKER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _valid_issue_body() -> str:
    return (
        "## Problem\n"
        "Missing template guard in local CLI.\n\n"
        "## Solution\n"
        "Validate bodies before calling gh.\n\n"
        "## Out of scope\n"
        "Remote per-event workflows.\n\n"
        "## Alternatives and risks\n"
        "Rejected a remote PR check because it duplicates local checks. Checked scripts/.\n\n"
        "## Proof\n"
        "`uv run pytest tests/test_gh_templates.py` passes.\n"
    )


def _valid_pr_body(issue_ref: str = "Closes #123") -> str:
    return (
        f"## Why\n"
        f"Enforce PR templates locally ({issue_ref}).\n\n"
        "## Change\n"
        "Added `scripts/bin/gh` and `scripts/gh_template_check.py`.\n\n"
        "## Tradeoffs and risks\n"
        "Direct calls to `/opt/homebrew/bin/gh` bypass the wrapper unless `scripts/bin` leads `PATH`.\n\n"
        "## Proof\n"
        "`uv run pytest tests/test_gh_templates.py` passed.\n\n"
        "## Not done\n"
        "None.\n"
    )


class TestTemplateContracts(unittest.TestCase):
    checker: ModuleType

    @classmethod
    def setUpClass(cls) -> None:
        cls.checker = _load_checker()

    def test_github_templates_match_checker_headings(self) -> None:
        issue_sections = self.checker.extract_sections(
            ISSUE_TEMPLATE_PATH.read_text(encoding="utf-8")
        )
        pr_sections = self.checker.extract_sections(PR_TEMPLATE_PATH.read_text(encoding="utf-8"))
        self.assertEqual(tuple(h for h, _ in issue_sections), self.checker.ISSUE_HEADINGS)
        self.assertEqual(tuple(h for h, _ in pr_sections), self.checker.PR_HEADINGS)

    def test_pr_issue_skill_lists_matching_headings_and_refs_rule(self) -> None:
        skill_text = SKILL_PATH.read_text(encoding="utf-8")
        listed_headings = re.findall(r"^- `## ([^`]+)`", skill_text, re.MULTILINE)
        expected = list(self.checker.ISSUE_HEADINGS) + list(self.checker.PR_HEADINGS)
        self.assertEqual(listed_headings, expected)
        self.assertIn("Refs #N", skill_text)
        self.assertIn("scripts/bin/gh", skill_text)

    def test_validate_body_accepts_valid_bodies(self) -> None:
        self.assertEqual(self.checker.validate_body("issue", _valid_issue_body()), [])
        self.assertEqual(
            self.checker.validate_body("pr", _valid_pr_body(), title="feat(ci): add wrapper"),
            [],
        )

    def test_validate_body_rejects_missing_out_of_order_and_empty_sections(self) -> None:
        missing = _valid_pr_body().replace("## Not done\nNone.\n", "")
        self.assertTrue(self.checker.validate_body("pr", missing))

        swapped = _valid_issue_body().replace(
            "## Problem\nMissing template guard in local CLI.\n\n## Solution\nValidate bodies before calling gh.",
            "## Solution\nValidate bodies before calling gh.\n\n## Problem\nMissing template guard in local CLI.",
        )
        self.assertTrue(self.checker.validate_body("issue", swapped))

        empty_section = _valid_pr_body().replace("None.\n", "\n")
        errs = self.checker.validate_body("pr", empty_section)
        self.assertTrue(any("must not be empty" in e for e in errs))

    def test_validate_body_rejects_untouched_template_placeholders(self) -> None:
        issue_raw = ISSUE_TEMPLATE_PATH.read_text(encoding="utf-8")
        pr_raw = PR_TEMPLATE_PATH.read_text(encoding="utf-8")
        issue_errs = self.checker.validate_body("issue", issue_raw)
        pr_errs = self.checker.validate_body("pr", pr_raw)
        self.assertEqual(len(issue_errs), len(self.checker.ISSUE_HEADINGS))
        self.assertEqual(len(pr_errs), len(self.checker.PR_HEADINGS))

    def test_validate_body_enforces_refs_on_main_red_and_reverts(self) -> None:
        bad_main_red = self.checker.validate_body(
            "pr",
            _valid_pr_body("Closes #245"),
            title="fix(ci): main-red recovery",
        )
        self.assertTrue(any("Refs #N" in e for e in bad_main_red))

        bad_revert = self.checker.validate_body(
            "pr",
            _valid_pr_body("Fixes #300"),
            branch="revert/300-bad-change",
        )
        self.assertTrue(any("Refs #N" in e for e in bad_revert))

        good_main_red = self.checker.validate_body(
            "pr",
            _valid_pr_body("Refs #245"),
            title="fix(ci): main-red recovery",
        )
        self.assertEqual(good_main_red, [])

    def test_validate_body_rejects_claude_attribution(self) -> None:
        coauthor = _valid_pr_body() + "\nCo-Authored-By: Claude <noreply@anthropic.com>\n"
        generated = _valid_issue_body() + "\nGenerated with Claude Code\n"
        self.assertTrue(self.checker.validate_body("pr", coauthor))
        self.assertTrue(self.checker.validate_body("issue", generated))


class TestGhWrapper(unittest.TestCase):
    def _write_fake_gh(self, bin_dir: Path, log_path: Path) -> None:
        fake_gh = bin_dir / "gh"
        fake_gh.write_text(
            "#!/usr/bin/env bash\n"
            f'python3 -c \'import json, sys; open(sys.argv[1], "a", encoding="utf-8").write(json.dumps(sys.argv[2:]) + "\\n")\' "{log_path}" "$@"\n'
            "exit 0\n",
            encoding="utf-8",
        )
        fake_gh.chmod(fake_gh.stat().st_mode | stat.S_IXUSR)

    def _run_wrapper(
        self,
        args: list[str],
        fake_bin: Path,
        *,
        stdin_text: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"
        return subprocess.run(
            [str(WRAPPER_PATH), *args],
            env=env,
            input=stdin_text,
            text=True,
            capture_output=True,
            check=False,
        )

    def test_passthrough_commands_and_metadata_only_edits_call_real_gh(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_bin = tmp_path / "bin"
            fake_bin.mkdir()
            log_path = tmp_path / "calls.log"
            self._write_fake_gh(fake_bin, log_path)

            res_list = self._run_wrapper(["pr", "list", "--state", "open"], fake_bin)
            self.assertEqual(res_list.returncode, 0, res_list.stderr)

            res_edit_title = self._run_wrapper(["pr", "edit", "12", "--title", "chore: x"], fake_bin)
            self.assertEqual(res_edit_title.returncode, 0, res_edit_title.stderr)

            calls = log_path.read_text(encoding="utf-8").splitlines()
            self.assertEqual(
                calls,
                [
                    '["pr", "list", "--state", "open"]',
                    '["pr", "edit", "12", "--title", "chore: x"]',
                ],
            )

    def test_wrapper_blocks_invalid_create_and_allows_valid_create(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_bin = tmp_path / "bin"
            fake_bin.mkdir()
            log_path = tmp_path / "calls.log"
            self._write_fake_gh(fake_bin, log_path)

            bad_pr = self._run_wrapper(
                ["pr", "create", "--title", "feat: x", "--body", "short body"],
                fake_bin,
            )
            self.assertNotEqual(bad_pr.returncode, 0)
            self.assertFalse(log_path.exists())

            fill_pr = self._run_wrapper(["pr", "create", "--fill"], fake_bin)
            self.assertNotEqual(fill_pr.returncode, 0)
            self.assertFalse(log_path.exists())

            good_issue = self._run_wrapper(
                ["issue", "create", "--title", "bug: x", "--body", _valid_issue_body()],
                fake_bin,
            )
            self.assertEqual(good_issue.returncode, 0, good_issue.stderr)

            good_pr_stdin = self._run_wrapper(
                ["pr", "create", "--title", "feat: x", "--body-file", "-"],
                fake_bin,
                stdin_text=_valid_pr_body(),
            )
            self.assertEqual(good_pr_stdin.returncode, 0, good_pr_stdin.stderr)
            self.assertEqual(len(log_path.read_text(encoding="utf-8").splitlines()), 2)
