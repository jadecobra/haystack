"""Tests for GitHub issue/PR templates, pr-issue skill parity, and local gh wrapper."""

from __future__ import annotations

import importlib.util
import json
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
GUARD_PATH = ROOT / "scripts" / "guard_gh_wrapper.py"
HOOKS_PATH = ROOT / ".agents" / "hooks.json"
WRAPPER_PATH = ROOT / "scripts" / "bin" / "gh"
ISSUE_TEMPLATE_PATH = ROOT / ".github" / "ISSUE_TEMPLATE" / "issue.md"
PR_TEMPLATE_PATH = ROOT / ".github" / "pull_request_template.md"
SKILL_PATH = ROOT / ".agents" / "skills" / "pr-issue" / "SKILL.md"


def _load_module(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_checker() -> ModuleType:
    return _load_module("gh_template_check", CHECKER_PATH)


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
        cwd: Path | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> subprocess.CompletedProcess[str]:
        env = os.environ.copy()
        env["PATH"] = f"{fake_bin}:{env.get('PATH', '')}"
        if extra_env:
            env.update(extra_env)
        return subprocess.run(
            [str(WRAPPER_PATH), *args],
            env=env,
            input=stdin_text,
            text=True,
            capture_output=True,
            check=False,
            cwd=cwd,
        )

    def _git(self, repo: Path, *cmd: str) -> None:
        subprocess.run(
            ["git", "-C", str(repo), *cmd],
            check=True,
            capture_output=True,
            text=True,
        )

    def _init_repo_with_origin(self, repo: Path) -> None:
        repo.mkdir(parents=True, exist_ok=True)
        self._git(repo, "init", "-b", "main")
        self._git(repo, "config", "user.email", "test@example.com")
        self._git(repo, "config", "user.name", "Test User")
        (repo / "a.txt").write_text("base\n", encoding="utf-8")
        self._git(repo, "add", "a.txt")
        self._git(repo, "commit", "-m", "chore: initial commit")
        self._git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")

    def _commit_file(self, repo: Path, name: str, content: str, message: str) -> None:
        (repo / name).write_text(content, encoding="utf-8")
        self._git(repo, "add", name)
        self._git(repo, "commit", "-m", message)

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
                extra_env={"GH_SKIP_BASE_CHECK": "1"},
            )
            self.assertEqual(good_pr_stdin.returncode, 0, good_pr_stdin.stderr)
            self.assertEqual(len(log_path.read_text(encoding="utf-8").splitlines()), 2)

    def test_pr_create_allows_single_commit_on_origin_base(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_bin = tmp_path / "bin"
            fake_bin.mkdir()
            log_path = tmp_path / "calls.log"
            self._write_fake_gh(fake_bin, log_path)
            repo = tmp_path / "repo"
            self._init_repo_with_origin(repo)
            self._git(repo, "checkout", "-b", "feat/clean")
            self._commit_file(repo, "b.txt", "clean\n", "feat: clean change")

            res = self._run_wrapper(
                ["pr", "create", "--title", "feat: clean", "--body", _valid_pr_body()],
                fake_bin,
                cwd=repo,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("feat: clean change", res.stderr)
            self.assertIn("origin/main..feat/clean (1)", res.stderr)
            self.assertEqual(len(log_path.read_text(encoding="utf-8").splitlines()), 1)

    def test_pr_create_blocks_stale_base_and_multi_commit_unless_overridden(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_bin = tmp_path / "bin"
            fake_bin.mkdir()
            log_path = tmp_path / "calls.log"
            self._write_fake_gh(fake_bin, log_path)
            repo = tmp_path / "repo"
            self._init_repo_with_origin(repo)

            self._git(repo, "checkout", "-b", "feat/stale")
            self._commit_file(repo, "stale.txt", "stale\n", "feat: stale work")
            self._git(repo, "checkout", "main")
            self._commit_file(repo, "main.txt", "advance\n", "chore: advance main")
            self._git(repo, "update-ref", "refs/remotes/origin/main", "HEAD")
            self._git(repo, "checkout", "feat/stale")

            stale_res = self._run_wrapper(
                ["pr", "create", "--title", "feat: stale", "--body", _valid_pr_body()],
                fake_bin,
                cwd=repo,
            )
            self.assertNotEqual(stale_res.returncode, 0)
            self.assertIn("merge-base", stale_res.stderr)
            self.assertIn("feat: stale work", stale_res.stderr)
            self.assertFalse(log_path.exists())

            self._git(repo, "checkout", "-b", "feat/multi", "origin/main")
            self._commit_file(repo, "u.txt", "unrelated\n", "feat: unrelated parent")
            self._commit_file(repo, "c.txt", "child\n", "feat: intended commit")

            multi_res = self._run_wrapper(
                ["pr", "create", "--title", "feat: multi", "--body", _valid_pr_body()],
                fake_bin,
                cwd=repo,
            )
            self.assertNotEqual(multi_res.returncode, 0)
            self.assertIn("2 commits found", multi_res.stderr)
            self.assertIn("feat: unrelated parent", multi_res.stderr)
            self.assertIn("feat: intended commit", multi_res.stderr)
            self.assertFalse(log_path.exists())

            # Override allows multi-commit PR while still printing commit log.
            override_res = self._run_wrapper(
                ["pr", "create", "--title", "feat: multi", "--body", _valid_pr_body()],
                fake_bin,
                cwd=repo,
                extra_env={"GH_SKIP_BASE_CHECK": "1"},
            )
            self.assertEqual(override_res.returncode, 0, override_res.stderr)
            self.assertIn("GH_SKIP_BASE_CHECK=1", override_res.stderr)
            self.assertIn("feat: unrelated parent", override_res.stderr)
            self.assertEqual(len(log_path.read_text(encoding="utf-8").splitlines()), 1)

    def test_pr_create_respects_base_flag_and_skips_missing_origin_base(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            fake_bin = tmp_path / "bin"
            fake_bin.mkdir()
            log_path = tmp_path / "calls.log"
            self._write_fake_gh(fake_bin, log_path)
            repo = tmp_path / "repo"
            self._init_repo_with_origin(repo)
            self._git(repo, "checkout", "-b", "release")
            self._commit_file(repo, "r.txt", "rel\n", "chore: release base")
            self._git(repo, "update-ref", "refs/remotes/origin/release", "HEAD")
            self._git(repo, "checkout", "-b", "fix/rel")
            self._commit_file(repo, "f.txt", "fix\n", "fix: release patch")

            res = self._run_wrapper(
                ["pr", "create", "--base", "release", "--title", "fix: rel", "--body", _valid_pr_body()],
                fake_bin,
                cwd=repo,
            )
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("origin/release..fix/rel (1)", res.stderr)

            missing_res = self._run_wrapper(
                ["pr", "create", "-B", "nonexistent", "--title", "fix: rel", "--body", _valid_pr_body()],
                fake_bin,
                cwd=repo,
            )
            self.assertEqual(missing_res.returncode, 0, missing_res.stderr)
            self.assertIn("origin/nonexistent not found; skipping", missing_res.stderr)


class TestGhWrapperGuardHook(unittest.TestCase):
    guard: ModuleType

    @classmethod
    def setUpClass(cls) -> None:
        cls.guard = _load_module("guard_gh_wrapper", GUARD_PATH)

    def test_hooks_json_registers_guard_script(self) -> None:
        config = json.loads(HOOKS_PATH.read_text(encoding="utf-8"))
        entries = config["guard-gh-wrapper"]["PreToolUse"]
        self.assertEqual(entries[0]["matcher"], "run_command")
        command = entries[0]["hooks"][0]["command"]
        script_path = (HOOKS_PATH.parent / command.split()[-1]).resolve()
        self.assertEqual(script_path, GUARD_PATH)

    def test_evaluate_command_denies_bare_and_absolute_gh_writes(self) -> None:
        denied = [
            "gh pr create --title x --body y",
            "git status && gh pr edit 12 --body y",
            "/opt/homebrew/bin/gh issue create --title x --body y",
            "env FOO=1 gh issue edit 405 --body y",
            "gh pr create --title 'a && b' --body y",
            "echo ok\ngh pr create --title x",
        ]
        for cmd in denied:
            result = self.guard.evaluate_command(cmd)
            self.assertEqual(result["decision"], "deny", cmd)
            self.assertIn("scripts/bin/gh", result["reason"])

    def test_evaluate_command_allows_wrapper_and_read_commands(self) -> None:
        allowed = [
            "./scripts/bin/gh pr create --title x --body y",
            "scripts/bin/gh issue edit 12 --body y",
            "/repo/scripts/bin/gh pr edit 12 --body y",
            'PATH="$PWD/scripts/bin:$PATH" gh pr create --title x --body y',
            "gh pr view 410",
            "gh issue list --state open",
            'echo "gh pr create --title x"',
        ]
        for cmd in allowed:
            result = self.guard.evaluate_command(cmd)
            self.assertEqual(result["decision"], "allow", cmd)

    def test_hook_cli_reads_stdin_payload(self) -> None:
        payload = json.dumps(
            {
                "toolCall": {
                    "name": "run_command",
                    "args": {"CommandLine": "gh pr create --title x --body y"},
                }
            }
        )
        res = subprocess.run(
            ["python3", str(GUARD_PATH)],
            input=payload,
            text=True,
            capture_output=True,
            check=True,
        )
        out = json.loads(res.stdout)
        self.assertEqual(out["decision"], "deny")

    def test_claude_code_cli_contract(self) -> None:
        deny_payload = json.dumps(
            {
                "tool_name": "Bash",
                "tool_input": {"command": "gh pr create --title x --body y"},
            }
        )
        deny_res = subprocess.run(
            ["python3", str(GUARD_PATH)],
            input=deny_payload,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(deny_res.returncode, 2)
        self.assertIn("scripts/bin/gh", deny_res.stderr)

        allow_payload = json.dumps(
            {
                "tool_name": "Bash",
                "tool_input": {"command": "./scripts/bin/gh pr create --title x"},
            }
        )
        allow_res = subprocess.run(
            ["python3", str(GUARD_PATH)],
            input=allow_payload,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(allow_res.returncode, 0)

    def test_pre_push_hook_checks_branch_against_origin_main(self) -> None:
        hook_path = ROOT / ".githooks" / "pre-push"
        checker_path = ROOT / "scripts" / "check_pr_base.sh"
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            (repo / "scripts").mkdir(parents=True)
            (repo / "scripts" / "check_pr_base.sh").write_text(
                checker_path.read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            (repo / "scripts" / "check_pr_base.sh").chmod(0o755)
            subprocess.run(["git", "-C", str(repo), "init", "-b", "main"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@example.com"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True, capture_output=True)
            (repo / "a.txt").write_text("a\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "a.txt"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "chore: base"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "update-ref", "refs/remotes/origin/main", "HEAD"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "checkout", "-b", "feat/x"], check=True, capture_output=True)
            (repo / "b.txt").write_text("b\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "b.txt"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "feat: one"], check=True, capture_output=True)
            one_sha = subprocess.run(
                ["git", "-C", str(repo), "rev-parse", "HEAD"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
            ok = subprocess.run(
                [str(hook_path)],
                input=f"refs/heads/feat/x {one_sha} refs/heads/feat/x {'0' * 40}\n",
                cwd=repo,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(ok.returncode, 0, ok.stderr)
            self.assertNotIn("warning:", ok.stderr)

            (repo / "c.txt").write_text("c\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "c.txt"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "feat: two"], check=True, capture_output=True)
            two_sha = subprocess.run(
                ["git", "-C", str(repo), "rev-parse", "HEAD"],
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
            multi = subprocess.run(
                [str(hook_path)],
                input=f"refs/heads/feat/x {two_sha} refs/heads/feat/x {'0' * 40}\n",
                cwd=repo,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(multi.returncode, 0, multi.stderr)
            self.assertIn("warning:", multi.stderr)
            self.assertIn("2 commits found", multi.stderr)

            subprocess.run(["git", "-C", str(repo), "checkout", "main"], check=True, capture_output=True)
            (repo / "d.txt").write_text("d\n", encoding="utf-8")
            subprocess.run(["git", "-C", str(repo), "add", "d.txt"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "commit", "-m", "chore: advance main"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "update-ref", "refs/remotes/origin/main", "HEAD"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(repo), "checkout", "feat/x"], check=True, capture_output=True)
            stale = subprocess.run(
                [str(hook_path)],
                input=f"refs/heads/feat/x {one_sha} refs/heads/feat/x {'0' * 40}\n",
                cwd=repo,
                text=True,
                capture_output=True,
                check=False,
            )
            self.assertEqual(stale.returncode, 0, stale.stderr)
            self.assertIn("warning:", stale.stderr)
            self.assertIn("merge-base", stale.stderr)
