"""Tests for .github/workflows/ci.yml frontend ESLint parity configuration."""

from __future__ import annotations

import re
import unittest
from pathlib import Path

CI_WORKFLOW_PATH = Path(__file__).resolve().parents[2] / ".github" / "workflows" / "ci.yml"


def _job_block(text: str, job_name: str) -> str:
    match = re.search(rf"(?m)^  {re.escape(job_name)}:\n(.*?)(?=^  [a-zA-Z0-9_-]+:\n|\Z)", text, re.DOTALL)
    assert match is not None, f"Missing job {job_name!r} in {CI_WORKFLOW_PATH}"
    return match.group(1)


class TestCiWorkflowEslintParity(unittest.TestCase):
    def test_frontend_job_runs_eslint_parity_after_install_and_build(self) -> None:
        text = CI_WORKFLOW_PATH.read_text(encoding="utf-8")
        backend_job = _job_block(text, "backend")
        frontend_job = _job_block(text, "frontend")

        uv_match = re.search(r"uses:\s*(astral-sh/setup-uv@\S+)", backend_job)
        self.assertIsNotNone(uv_match, "Expected astral-sh/setup-uv in backend job")
        assert uv_match is not None
        uv_pin = uv_match.group(1)

        install_idx = frontend_job.index("- name: Install and build")
        after_install = frontend_job[install_idx:]

        self.assertIn(f"uses: {uv_pin}", after_install)
        self.assertRegex(
            after_install,
            r"uses:\s*actions/setup-python@v7\s*\n\s*with:\s*\n\s*python-version:\s*[\"']?3\.12[\"']?",
        )

        parity_match = re.search(
            r"- name: ESLint parity\n(.*?)(?=\n      - |\n      #|\Z)",
            after_install,
            re.DOTALL,
        )
        self.assertIsNotNone(parity_match, "Expected 'ESLint parity' step after Install and build")
        assert parity_match is not None
        parity_step = parity_match.group(1)

        self.assertRegex(parity_step, r"working-directory:\s*\.")
        self.assertIn("uv --directory backend sync --group dev", parity_step)
        self.assertIn("uv --directory backend run pytest tests/test_no_comments.py -k EslintParity", parity_step)
        self.assertNotIn("SKIP_ESLINT_PARITY", parity_step)

    def test_backend_job_keeps_skip_eslint_parity(self) -> None:
        text = CI_WORKFLOW_PATH.read_text(encoding="utf-8")
        backend_job = _job_block(text, "backend")
        self.assertRegex(backend_job, r'SKIP_ESLINT_PARITY:\s*["\']1["\']')
