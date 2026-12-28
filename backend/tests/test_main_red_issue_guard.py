"""Guard the main-red workflow: file on failures and auto-close on matching recovery."""

import json
import os
import stat
import subprocess
import tempfile
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "main-red-issue.yml"

TRACK_RUN_CONCLUSIONS = frozenset({"failure", "timed_out", "startup_failure", "success"})

TRACK_JOB_IF = """\
if: >-
      github.event.workflow_run.event != 'pull_request' &&
      github.event.workflow_run.event != 'pull_request_target' &&
      (github.event.workflow_run.conclusion == 'failure' ||
       github.event.workflow_run.conclusion == 'timed_out' ||
       github.event.workflow_run.conclusion == 'startup_failure' ||
       github.event.workflow_run.conclusion == 'success')"""


def should_run_track(event: str, conclusion: str) -> bool:
    return (
        event not in {"pull_request", "pull_request_target"}
        and conclusion in TRACK_RUN_CONCLUSIONS
    )


def extract_step_script(workflow_text: str) -> str:
    _, after = workflow_text.split("run: |\n", 1)
    return textwrap.dedent(after)


def run_workflow_script(
    script: str,
    *,
    conclusion: str,
    wf_name: str,
    run_url: str,
    open_issues: list[dict[str, object]],
) -> tuple[subprocess.CompletedProcess[str], list[list[str]]]:
    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        log_path = tmp_path / "gh_calls.jsonl"
        issues_path = tmp_path / "issues.json"
        issues_path.write_text(json.dumps(open_issues), encoding="utf-8")

        fake_gh = tmp_path / "gh"
        fake_gh.write_text(
            textwrap.dedent(
                f"""\
                #!/usr/bin/env python3
                import json, sys
                from pathlib import Path

                args = sys.argv[1:]
                log_path = Path({str(log_path)!r})
                with log_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(args) + "\\n")
                if args[:2] == ["issue", "list"]:
                    sys.stdout.write(Path({str(issues_path)!r}).read_text(encoding="utf-8"))
                """
            ),
            encoding="utf-8",
        )
        fake_gh.chmod(fake_gh.stat().st_mode | stat.S_IXUSR)

        env = os.environ.copy()
        env.update(
            {
                "PATH": f"{tmp_path}{os.pathsep}{env.get('PATH', '')}",
                "GH_TOKEN": "test-token",
                "GH_REPO": "jadecobra/haystack",
                "CONCLUSION": conclusion,
                "RUN_URL": run_url,
                "WF_NAME": wf_name,
                "ASSIGNEE": "jakeitegsy",
            }
        )
        proc = subprocess.run(
            ["bash", "-c", script],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        calls = (
            [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
            if log_path.exists()
            else []
        )
        return proc, calls


class TestMainRedIssueGuard(unittest.TestCase):
    text: str
    script: str

    @classmethod
    def setUpClass(cls) -> None:
        cls.text = WORKFLOW.read_text(encoding="utf-8")
        cls.script = extract_step_script(cls.text)

    def test_job_if_matches_pinned_text(self) -> None:
        self.assertIn(TRACK_JOB_IF, self.text)

    def test_workflow_targets_main_branch_only(self) -> None:
        self.assertIn("branches: [main]", self.text)

    def test_conclusion_predicate(self) -> None:
        cases = (
            ("push", "success", True),
            ("push", "failure", True),
            ("push", "timed_out", True),
            ("push", "startup_failure", True),
            ("push", "cancelled", False),
            ("pull_request", "failure", False),
            ("pull_request", "success", False),
            ("pull_request_target", "failure", False),
            ("pull_request_target", "timed_out", False),
            ("pull_request_target", "success", False),
            ("schedule", "failure", True),
            ("schedule", "success", True),
        )
        for event, conclusion, expected in cases:
            with self.subTest(event=event, conclusion=conclusion):
                self.assertEqual(should_run_track(event, conclusion), expected)

    def test_failure_opens_issue_when_none_matches(self) -> None:
        proc, calls = run_workflow_script(
            self.script,
            conclusion="failure",
            wf_name="CI",
            run_url="https://github.com/jadecobra/haystack/actions/runs/101",
            open_issues=[{"number": 7, "title": "main is red: Deploy website"}],
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(calls[0][:2], ["issue", "list"])
        self.assertEqual(calls[1][:3], ["label", "create", "main-red"])
        self.assertEqual(calls[2][:2], ["issue", "create"])
        self.assertIn("main is red: CI", calls[2])
        self.assertIn("https://github.com/jadecobra/haystack/actions/runs/101", calls[2][calls[2].index("--body") + 1])

    def test_failure_comments_once_when_issue_already_open(self) -> None:
        proc, calls = run_workflow_script(
            self.script,
            conclusion="failure",
            wf_name="CI",
            run_url="https://github.com/jadecobra/haystack/actions/runs/102",
            open_issues=[{"number": 42, "title": "main is red: CI"}],
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            calls[1:],
            [
                [
                    "issue",
                    "comment",
                    "42",
                    "--body",
                    "Still red: https://github.com/jadecobra/haystack/actions/runs/102 (failure).",
                ]
            ],
        )

    def test_success_closes_only_matching_workflow_issue(self) -> None:
        proc, calls = run_workflow_script(
            self.script,
            conclusion="success",
            wf_name="CI",
            run_url="https://github.com/jadecobra/haystack/actions/runs/201",
            open_issues=[
                {"number": 7, "title": "main is red: Deploy website"},
                {"number": 42, "title": "main is red: CI"},
            ],
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(
            calls[1:],
            [
                [
                    "issue",
                    "close",
                    "42",
                    "--comment",
                    "Recovery: https://github.com/jadecobra/haystack/actions/runs/201 (success). CI is green on main.",
                ]
            ],
        )

    def test_success_ignores_other_workflow_issues(self) -> None:
        proc, calls = run_workflow_script(
            self.script,
            conclusion="success",
            wf_name="CI",
            run_url="https://github.com/jadecobra/haystack/actions/runs/202",
            open_issues=[{"number": 7, "title": "main is red: Deploy website"}],
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(calls), 1)
        self.assertIn("no open main-red issue for CI: no change", proc.stdout)

    def test_success_handles_zero_open_issues(self) -> None:
        proc, calls = run_workflow_script(
            self.script,
            conclusion="success",
            wf_name="CI",
            run_url="https://github.com/jadecobra/haystack/actions/runs/203",
            open_issues=[],
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(calls), 1)
        self.assertIn("no open main-red issue for CI: no change", proc.stdout)

    def test_cancelled_conclusion_makes_no_changes(self) -> None:
        proc, calls = run_workflow_script(
            self.script,
            conclusion="cancelled",
            wf_name="CI",
            run_url="https://github.com/jadecobra/haystack/actions/runs/204",
            open_issues=[{"number": 42, "title": "main is red: CI"}],
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(len(calls), 1)
        self.assertIn("conclusion cancelled: no change", proc.stdout)
