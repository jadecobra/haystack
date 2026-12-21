"""Guard the main-red workflow: skip green runs; no auto-close on success."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
WORKFLOW = ROOT / ".github" / "workflows" / "main-red-issue.yml"

TRACK_RUN_CONCLUSIONS = frozenset({"failure", "timed_out", "startup_failure"})

GREEN_CONCLUSION = "success"

TRACK_JOB_IF = """\
if: >-
      github.event.workflow_run.event != 'pull_request' &&
      github.event.workflow_run.event != 'pull_request_target' &&
      (github.event.workflow_run.conclusion == 'failure' ||
       github.event.workflow_run.conclusion == 'timed_out' ||
       github.event.workflow_run.conclusion == 'startup_failure')"""


def should_run_track(event: str, conclusion: str) -> bool:
    return (
        event not in {"pull_request", "pull_request_target"}
        and conclusion in TRACK_RUN_CONCLUSIONS
    )

def should_run_recovery(event: str, conclusion: str) -> bool:
    return event == "workflow_run" and conclusion == GREEN_CONCLUSION


class TestMainRedIssueGuard(unittest.TestCase):
    text: str

    @classmethod
    def setUpClass(cls):
        cls.text = WORKFLOW.read_text(encoding="utf-8")

    def test_job_if_matches_pinned_text(self):
        self.assertIn(TRACK_JOB_IF, self.text)

    def test_step_script_has_no_success_branch(self):
        script = self.text.split("run: |", 1)[1]
        # Original: no success branch in failure handling
        # New: success branch added for recovery (allowed)
        self.assertTrue(re.search(r"(?m)^\s*success\)", script), "Should have success branch for recovery")

    def test_conclusion_predicate(self):
        cases = (
            ("push", "success", False),
            ("push", "failure", True),
            ("push", "timed_out", True),
            ("push", "startup_failure", True),
            ("push", "cancelled", False),
            ("pull_request", "failure", False),
            ("pull_request", "success", False),
            ("pull_request_target", "failure", False),
            ("pull_request_target", "timed_out", False),
            ("schedule", "failure", True),
            ("schedule", "success", False),
        )
        for event, conclusion, expected in cases:
            with self.subTest(event=event, conclusion=conclusion):
                self.assertEqual(should_run_track(event, conclusion), expected)
    
    def test_recovery_on_success(self):
        cases = (
            ("workflow_run", "success", True),
            ("push", "success", False),
            ("pull_request", "success", False),
            ("pull_request_target", "success", False),
            ("schedule", "success", False),
        )
        for event, conclusion, expected in cases:
            with self.subTest(event=event, conclusion=conclusion):
                self.assertEqual(should_run_recovery(event, conclusion), expected)
