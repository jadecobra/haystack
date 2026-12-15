"""Docs must quote LOCKED_LABELS, match workflows and data files, and not revive dropped stack claims."""

from __future__ import annotations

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
from tests.workflow_contract import (
    WORKFLOWS_DIR,
    dispatches_deploy_workflow,
    github_token_trunk_violations,
    parse_workflow_spec,
    parse_yaml_document,
    shell_words,
    vercel_root_cwd_violations,
    workflow_files,
)

ROOT = Path(__file__).resolve().parents[2]
SPEC = (ROOT / "spec.md").read_text()
README = (ROOT / "README.md").read_text()
LOCKED_LABELS_TS = (ROOT / "frontend" / "lib" / "locked-labels.ts").read_text()
LOCKED_GROUPS_TS = (ROOT / "frontend" / "lib" / "locked-groups.ts").read_text()
METRICS_CATALOG_TS = (ROOT / "frontend" / "lib" / "metrics-catalog.ts").read_text()

BANNED_IN_SPEC = ("AWS Lambda", "ElastiCache", "API Gateway", "CloudFront", "ao start")
BANNED_IN_README = ("ao start", "AWS Lambda")

FEATURES_DIR = ROOT / ".cursor" / "skills" / "verify-haystack" / "features"
LINKED_DOCS = (ROOT / "AGENTS.md", ROOT / "docs" / "CONTEXT.md", FEATURES_DIR / "README.md")
MARKDOWN_LINK = re.compile(r"\[[^\]]*\]\(<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\)")
URL_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")


def _ts_string_literals(text: str) -> list[str]:
    return re.findall(r'"([^"\\]*(?:\\.[^"\\]*)*)"', text)


def _relative_link_targets(doc: Path) -> list[Path]:
    targets: list[Path] = []
    for target in MARKDOWN_LINK.findall(doc.read_text(encoding="utf-8")):
        if target.startswith("#") or URL_SCHEME.match(target):
            continue
        targets.append(doc.parent / target.split("#", 1)[0])
    return targets


class TestDocsContract(unittest.TestCase):
    def test_spec_lists_every_locked_label(self) -> None:
        self.assertEqual([label for label in LOCKED_LABELS if label not in SPEC], [])

    def test_spec_label_order_matches_contract(self) -> None:
        listed = [
            line[2:].strip()
            for line in SPEC.splitlines()
            if line.startswith("- ") and line[2:].strip() in LOCKED_LABELS
        ]
        self.assertEqual(listed, list(LOCKED_LABELS))

    def test_spec_omits_dropped_stack(self) -> None:
        self.assertEqual([phrase for phrase in BANNED_IN_SPEC if phrase in SPEC], [])

    def test_readme_omits_dropped_stack(self) -> None:
        self.assertEqual([phrase for phrase in BANNED_IN_README if phrase in README], [])

    def test_readme_does_not_fork_the_label_list(self) -> None:
        listed = [label for label in LOCKED_LABELS if label in README]
        self.assertEqual(
            listed,
            [],
            "README must not copy LOCKED_LABELS; point at contract instead",
        )

    def test_frontend_locked_labels_match_contract(self) -> None:
        self.assertEqual(_ts_string_literals(LOCKED_LABELS_TS), list(LOCKED_LABELS))

    def test_frontend_locked_groups_match_contract(self) -> None:
        literal = LOCKED_GROUPS_TS.split("LOCKED_GROUPS: readonly LockedGroup[] = ", 1)[1]
        self.assertEqual(json.loads(literal.rsplit(";", 1)[0]), groups_payload())

    def test_metrics_catalog_labels_match_contract(self) -> None:
        self.assertEqual(re.findall(r'label:\s*"([^"]+)"', METRICS_CATALOG_TS), list(LOCKED_LABELS))

    def test_analysis_response_cik_is_optional(self) -> None:
        field = AnalysisResponse.model_fields["cik"]
        self.assertFalse(field.is_required())
        self.assertIsNone(field.default)

    def test_analyze_fixture_returns_cik_string(self) -> None:
        with mock.patch.dict(os.environ, {"HAYSTACK_PREFER_FIXTURE": "1"}):
            response = TestClient(app).get("/analyze/AAPL")
        self.assertEqual(response.status_code, 200)
        cik = response.json().get("cik")
        self.assertIsInstance(cik, str)
        self.assertTrue(cik)

    def test_main_red_issue_watches_real_workflows(self) -> None:
        specs = {p.name: parse_workflow_spec(p.read_text(encoding="utf-8")) for p in workflow_files()}
        actual = {wf.name for wf in specs.values() if wf.name is not None}
        scheduled = [wf.name for wf in specs.values() if wf.name is not None and wf.has_schedule]
        watched = list(specs["main-red-issue.yml"].watched_workflows)
        self.assertEqual([name for name in watched if name not in actual], [])
        self.assertTrue(scheduled)
        self.assertEqual(
            [name for name in scheduled if name not in watched],
            [],
            "scheduled workflows must be listed in main-red-issue.yml",
        )
        self.assertIn("S&P 1500 GICS map refresh", watched)
        self.assertIn("US ICB taxonomy refresh", watched)

    def test_backend_data_files_are_read_and_cataloged(self) -> None:
        data_files = sorted(p.name for p in (ROOT / "backend" / "data").glob("*.json"))
        self.assertTrue(data_files)
        app_src = "\n".join(p.read_text(encoding="utf-8") for p in (ROOT / "backend" / "app").rglob("*.py"))
        context = (ROOT / "docs" / "CONTEXT.md").read_text(encoding="utf-8")
        unread = [n for n in data_files if not re.search(rf"(?<![\w-]){re.escape(n)}", app_src)]
        uncataloged = [n for n in data_files if f"`{n}`" not in context]
        self.assertEqual(unread, [], "backend/data files must be referenced in backend/app")
        self.assertEqual(uncataloged, [], "backend/data files must be listed in docs/CONTEXT.md")

    def test_relative_markdown_links_resolve(self) -> None:
        targets = [(doc, target) for doc in LINKED_DOCS for target in _relative_link_targets(doc)]
        self.assertTrue(targets)
        broken = [
            f"{doc.relative_to(ROOT)} -> {target.relative_to(doc.parent)}"
            for doc, target in targets
            if not target.exists()
        ]
        self.assertEqual(broken, [])

    def test_verify_haystack_features_are_indexed(self) -> None:
        linked = {target.resolve() for target in _relative_link_targets(FEATURES_DIR / "README.md")}
        unlinked = sorted(
            p.name for p in FEATURES_DIR.glob("*.md") if p.name != "README.md" and p.resolve() not in linked
        )
        self.assertEqual(unlinked, [], "features/*.md must be linked in features/README.md")

    def test_peer_row_keys_match_pydantic_model(self) -> None:
        self.assertEqual(set(ROW_KEYS), set(PeerRow.model_fields) - {"current", "missing"})

    def test_verify_haystack_http_matches_schema_version_and_row_count(self) -> None:
        http_helper = (ROOT / ".cursor" / "skills" / "verify-haystack" / "helpers" / "http").read_text(
            encoding="utf-8"
        )
        self.assertIn(f'"schema_version":"{SCHEMA_VERSION}"', http_helper)
        self.assertIn(f'"row_count":{len(LOCKED_LABELS)}', http_helper)

    def test_deploy_catchup_removed_and_vercel_git_deploy_disabled(self) -> None:
        self.assertFalse((WORKFLOWS_DIR / "deploy-catchup.yml").exists())
        self.assertFalse((WORKFLOWS_DIR / "deploy-catchup.yaml").exists())
        context = (ROOT / "docs" / "CONTEXT.md").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r"deploy[- ]catch-?up", context, re.IGNORECASE))
        for wf_path in workflow_files():
            raw = wf_path.read_text(encoding="utf-8")
            self.assertIsNone(
                re.search(r"deploy[- ]catch-?up", raw, re.IGNORECASE),
                f"stale deploy-catchup reference in {wf_path.name}",
            )
            wf = parse_workflow_spec(raw)
            if wf.has_schedule:
                self.assertFalse(
                    dispatches_deploy_workflow(wf),
                    f"scheduled workflow {wf_path.name} must not dispatch deploy.yml",
                )
        vercel_cfg = json.loads((ROOT / "frontend" / "vercel.json").read_text(encoding="utf-8"))
        self.assertIs(vercel_cfg.get("git", {}).get("deploymentEnabled", {}).get("main"), False)

    def test_deploy_workflow_triggers_concurrency_and_live_gate(self) -> None:
        deploy = parse_workflow_spec((WORKFLOWS_DIR / "deploy.yml").read_text(encoding="utf-8"))
        self.assertIsNotNone(deploy.name)
        self.assertIsInstance(deploy.triggers, dict)
        push_cfg = deploy.triggers.get("push")
        self.assertIsInstance(push_cfg, dict)
        for absent in ("branches-ignore", "paths", "paths-ignore"):
            self.assertIsNone(push_cfg.get(absent))
        self.assertIn("main", push_cfg.get("branches") or [])
        self.assertIn("workflow_dispatch", deploy.triggers)
        self.assertNotIn("pull_request", deploy.triggers)
        self.assertNotIn("pull_request_target", deploy.triggers)
        self.assertEqual(deploy.concurrency.get("group"), "deploy-production")
        self.assertEqual(deploy.concurrency.get("cancel-in-progress"), "false")

        prove_live = next((j for j in deploy.jobs if j.job_id == "prove-live"), None)
        assert prove_live is not None
        self.assertEqual(set(prove_live.needs), {"deploy-frontend", "deploy-api"})
        self.assertTrue(any(s.run_script and "live-origin" in s.run_script for s in prove_live.steps))
        prod_ct = parse_workflow_spec((WORKFLOWS_DIR / "click-through-prod.yml").read_text(encoding="utf-8"))
        self.assertEqual(list(prod_ct.watched_workflows), [deploy.name])

    def test_deploy_frontend_runs_vercel_cli_from_repo_root(self) -> None:
        deploy_text = (WORKFLOWS_DIR / "deploy.yml").read_text(encoding="utf-8")
        self.assertEqual(vercel_root_cwd_violations(deploy_text), [])

    def test_workflows_forbid_auto_merge_and_github_token_trunk_pushes(self) -> None:
        all_trunk_jobs: list[tuple[str, str]] = []
        all_violations: list[str] = []
        for wf_path in workflow_files():
            tj, errs = github_token_trunk_violations(wf_path.name, wf_path.read_text(encoding="utf-8"))
            all_trunk_jobs.extend(tj)
            all_violations.extend(errs)
        self.assertIn(("screen-sp500.yml", "build"), all_trunk_jobs)
        self.assertEqual(all_violations, [])

    def test_workflow_guard_evaluators_accept_valid_and_catch_faults(self) -> None:
        doc = parse_yaml_document(
            '"on": {\n  push: { branches: [main] },\n  workflow_dispatch:\n} # c\n'
            'permissions: "write-all"\njobs:\n  b:\n    steps:\n'
            '      -   name: multi\n            line\n          run: |2\n'
            '              # - cron: "0 0 * * *"\n              echo "${#arr[@]}"\n'
            "      -   run: >-\n            first\n            second\n\n            third\n"
        )
        self.assertEqual(doc["on"], {"push": {"branches": ["main"]}, "workflow_dispatch": None})
        self.assertEqual(doc["permissions"], "write-all")
        self.assertIn('# - cron: "0 0 * * *"', doc["jobs"]["b"]["steps"][0]["run"])
        self.assertIn("${#arr[@]}", doc["jobs"]["b"]["steps"][0]["run"])
        self.assertEqual(doc["jobs"]["b"]["steps"][1]["run"], "first second\nthird")
        with self.assertRaises(ValueError):
            parse_yaml_document("on: { push: [main }")
        self.assertEqual(shell_words('echo "a b" \'c\''), ["echo", "a b", "c"])
        long_gha_expr = "${{{{''" + "'" * 10000
        self.assertEqual(shell_words(f"vercel pull --token {long_gha_expr}"), ["vercel", "pull", "--token", long_gha_expr])

        def v_wf(body: str, hdr: str = "") -> str:
            return f"jobs:\n  deploy-frontend:\n{hdr}    steps:\n{body}"

        v_seq = "          vercel pull\n          vercel build --prod\n          vercel deploy --prebuilt --prod"
        vercel_cases = (
            ("valid-basic", v_wf(f"      - run: |\n{v_seq}"), True),
            (
                "valid-gha-expr",
                v_wf(
                    "      - run: |\n"
                    "          vercel pull --token ${{ 'a''b}} && cd frontend' }}\n"
                    "          vercel build --prod\n"
                    "          vercel deploy --prebuilt --prod"
                ),
                True,
            ),
            (
                "valid-subshell",
                v_wf(
                    "      - run: |\n"
                    "          (cd frontend && pnpm build) && FOO=1 npx vercel deploy --prebuilt --prod\n"
                    "          pnpm dlx vercel pull --cwd $GITHUB_WORKSPACE\n"
                    "          pnpm exec vercel build --prod --build-env deploy=1"
                ),
                True,
            ),
            (
                "valid-arith-loop",
                v_wf(
                    "      - run: |\n"
                    "          for ((i=0; i<2; i++)); do echo ok; done\n"
                    "          ( (( x = 1 + 2 )) && cd frontend ) && vercel pull && vercel build --prod && vercel deploy --prebuilt --prod"
                ),
                True,
            ),
            ("bad-cd", v_wf("      - run: cd frontend && vercel pull && vercel build --prod && vercel deploy --prebuilt --prod"), False),
            ("bad-subshell-cd", v_wf("      - run: |\n          vercel pull\n          vercel build --prod\n          (cd frontend && vercel deploy --prebuilt --prod)"), False),
            ("bad-step-wd", v_wf(f"      - working-directory: frontend\n        run: |\n{v_seq}"), False),
            ("bad-job-wd", v_wf(f"      - run: |\n{v_seq}", "    defaults:\n      run:\n        working-directory: frontend\n"), False),
            ("bad-cwd", v_wf("      - run: |\n          vercel pull --cwd frontend\n          vercel build --prod\n          vercel deploy --prebuilt --prod"), False),
            ("bad-pnpm-dir", v_wf("      - run: |\n          pnpm --dir frontend exec vercel pull\n          vercel build --prod\n          vercel deploy --prebuilt --prod"), False),
            ("bad-build-env", v_wf("      - run: |\n          vercel pull\n          vercel build --prod --build-env deploy=1"), False),
            ("bad-pos-path", v_wf(f"      - run: |\n{v_seq} frontend"), False),
        )
        for label, wf_yaml, exp in vercel_cases:
            with self.subTest(vercel=label):
                self.assertEqual(vercel_root_cwd_violations(wf_yaml) == [], exp)

        app_hdr = (
            "permissions:\n  contents: read\njobs:\n  j:\n    steps:\n"
            "      - id: app\n        uses: actions/create-github-app-token@v3\n"
            "        with:\n          app-id: a\n          private-key: k\n"
            "      - uses: actions/checkout@v7\n        with:\n          token: ${{ steps.app.outputs.token }}\n"
        )

        def j_wf(steps: str, hdr: str = "") -> str:
            return f"jobs:\n  j:\n{hdr}    steps:\n{steps}"

        trunk_cases: tuple[tuple[str, str, list[tuple[str, str]], bool], ...] = (
            (
                "valid-bot-tags",
                "env:\n  BASE: main\n"
                + j_wf('      - uses: actions/checkout@v7\n      - run: |\n          b="bot/$BASE"\n          git push --force origin "HEAD:refs/heads/$b"\n          git push --tags origin'),
                [],
                True,
            ),
            (
                "valid-app-wrap",
                app_hdr
                + "      - uses: actions/checkout@v7\n        with:\n          path: sub\n"
                + '      - env:\n          GH_TOKEN: ${{ github.token }}\n        run: |\n          echo "note @github.token"\n          env X=1 command /usr/bin/git push origin HEAD:main',
                [("wf.yml", "j")],
                True,
            ),
            (
                "valid-workspace-co",
                app_hdr.replace("token: ${{ steps.app.outputs.token }}\n", "path: ${{ github.workspace }}\n          token: ${{ steps.app.outputs.token }}\n")
                + "      - run: git push origin HEAD:main",
                [("wf.yml", "j")],
                True,
            ),
            (
                "bad-sq-prefix",
                j_wf("      - uses: actions/checkout@v7\n      - run: |\n          b='bot/ok'\n          b=\"bot/x\" echo ok\n          git push origin 'HEAD:refs/heads/$b'"),
                [("wf.yml", "j")],
                False,
            ),
            ("bad-pr-merge", j_wf("      - run: gh pr merge 42 --auto"), [], False),
            ("bad-api-merge", j_wf("      - run: gh api repos/o/r/pulls/1/merge -X PUT"), [], False),
            ("bad-api-main", j_wf("      - run: gh api repos/o/r/git/refs -fref=refs/heads/main -f sha=abc"), [], False),
            ("bad-api-master", j_wf("      - run: gh api repos/o/r/git/refs/heads/master -X PATCH -f sha=abc"), [], False),
            ("bad-api-gql", j_wf("      - run: gh api graphql -f query='mutation { mergePullRequest(input:{}) { clientMutationId } }'"), [], False),
            ("bad-js-multi", j_wf("      - uses: actions/github-script@v7\n        with:\n          script: |\n            const r = 'refs/heads/main';\n            await github.rest.git.updateRef({ ref: r })"), [], False),
            ("bad-js-repos", j_wf("      - uses: actions/github-script@v7\n        with:\n          script: await github.rest.repos.merge({ base: 'main', head: 'x' })"), [], False),
            ("bad-js-req", j_wf("      - uses: actions/github-script@v7\n        with:\n          script: await octokit.request('PUT /repos/o/r/pulls/1/merge')"), [], False),
            (
                "bad-write-perm",
                "permissions:\n  contents: read\n"
                + j_wf(
                    "      - id: app\n        uses: actions/create-github-app-token@v3\n        with:\n          app-id: a\n          private-key: k\n"
                    "      - uses: actions/checkout@v7\n        with:\n          token: ${{ steps.app.outputs.token }}\n      - run: git push origin HEAD:main",
                    '    permissions: "write-all"\n',
                ),
                [("wf.yml", "j")],
                False,
            ),
            ("bad-2nd-push", app_hdr + "      - run: git push origin HEAD:main\n      - uses: actions/checkout@v7\n      - run: git push origin HEAD:main", [("wf.yml", "j")], False),
            ("bad-workspace-co-no-tok", app_hdr + "      - uses: actions/checkout@v7\n        with:\n          path: ${{ github.workspace }}\n      - run: git push origin HEAD:main", [("wf.yml", "j")], False),
            ("bad-persist-0", app_hdr.replace("token: ${{ steps.app.outputs.token }}", "token: ${{ steps.app.outputs.token }}\n          persist-credentials: false") + "      - run: git push origin HEAD:main", [("wf.yml", "j")], False),
            ("bad-setup-git", app_hdr + "      - run: |\n          gh auth setup-git\n          git push origin HEAD:main", [("wf.yml", "j")], False),
            ("bad-set-url", app_hdr + "      - run: |\n          git remote set-url origin https://github.com/o/r.git\n          git push origin HEAD:main", [("wf.yml", "j")], False),
            ("bad-tok-url", app_hdr + "      - run: git push https://${{ github.token }}@github.com/o/r.git main", [("wf.yml", "j")], False),
            ("bad-arith-push", j_wf("      - run: |\n          (( x = 1 + 2 )) && git push origin HEAD:main"), [("wf.yml", "j")], False),
        )
        for label, wf_yaml, exp_jobs, exp_ok in trunk_cases:
            with self.subTest(trunk=label):
                jobs, errs = github_token_trunk_violations("wf.yml", wf_yaml)
                self.assertEqual(jobs, exp_jobs)
                self.assertEqual(errs == [], exp_ok, errs)

        dispatch_cases = (
            ("flag-order", 'gh workflow run -R "$R" deploy.yml', True),
            ("api-dispatch", "gh api repos/o/r/actions/workflows/deploy.yml/dispatches -X POST", True),
            ("other", "gh workflow run ci.yml --ref main", False),
        )
        for label, cmd, exp in dispatch_cases:
            with self.subTest(dispatch=label):
                wf = parse_workflow_spec(
                    f"on:\n  schedule:\n    - cron: '0 0 * * *'\njobs:\n  j:\n    steps:\n      - run: {cmd}"
                )
                self.assertEqual(dispatches_deploy_workflow(wf), exp)
