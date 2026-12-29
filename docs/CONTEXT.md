# Haystack Context and Change-Impact Map

This file indexes committed data ownership and cross-component change impact.

## Data assets in backend/data/

| File | Kind | Owner or generator | Readers |
|---|---|---|---|
| `cik_predecessors.json` | Factory (hand-authored) | Manual edits with filing citations | `backend/app/edgar.py` |
| `share_classes.json` | Factory (hand-authored) | Manual edits with ratio citations | `backend/app/share_classes.py` |
| `share_class_counts.json` | Product (generated) | `longmuch share-classes-refresh` via `.github/workflows/screen-sp500.yml` | `backend/app/share_classes.py` |
| `sp1500_map.json` | Product (generated) | `python -m app.sp1500_map` via `.github/workflows/sp500-map.yml` | `backend/app/sp1500_map.py`, `classification.py`, `screen.py`, `sic_peers.py` |
| `us_taxonomy.json` | Product (generated) | `python -m app.us_taxonomy` via `.github/workflows/us-taxonomy.yml` | `backend/app/us_taxonomy.py`, `classification.py`, `sic_peers.py` |
| `sic_peers.json` | Product (generated) | `python -m app.sic_peers` via `sic-peers.yml` and `us-taxonomy.yml` | `backend/app/sic_peers.py`, `classification.py`, `screen.py` |
| `peer_metrics.json` | Product (generated) | `python -m app.peer_metrics` via `.github/workflows/sic-peers.yml` | `backend/app/peer_metrics.py` |
| `sp1500-oe-yield.json` | Product (generated) | `longmuch screen-build --universe sp1500 --seed` via `screen-sp500.yml` | `backend/app/screen.py`, `peer_metrics.py`, `frontend/public/screen/sp1500-oe-yield.json` |
| `sp500-oe-yield.json` | Product (sliced copy) | `screen.slice_payload` inside `screen_build` via `screen-sp500.yml` | `backend/app/screen.py`, `peer_metrics.py`, `frontend/public/screen/sp500-oe-yield.json` |
| `backtest-oe-yield.json` | Product (generated) | `python -m app.backtest` (manual offline run) | `backend/tests/test_backtest.py`, `frontend/public/backtest/backtest-oe-yield.json`, `frontend/app/backtest/page.tsx` |

Runtime caches live under gitignored `backend/.cache/`. Never treat `backend/.cache/` as committed source.

Despite its legacy filename, `sic_peers.json` ranks peers in three tiers: S&P 1500 GICS (`gics`, widening from sub-industry to sector), NASDAQ ICB (`icb`, widening to `icb_sector`), and SEC SIC (`sic`, widening to `sic3`). `peer_metrics.json` holds comparison rows for non-S&P peers referenced by `sic_peers.json`.

## Change-impact index

| If you change | Hits | Does not hit |
|---|---|---|
| `LOCKED_LABELS` or `LOCKED_GROUPS` in `backend/app/metrics.py` | `spec.md`, `frontend/lib/locked-labels.ts`, `frontend/lib/metrics-catalog.ts`, `backend/tests/test_docs_contract.py`, `backend/tests/test_frontend_parity.py`, `.cursor/skills/verify-haystack/helpers/http` | `backend/data/sp1500-oe-yield.json` schema or peer rows |
| `SCHEMA_VERSION` in `backend/app/metrics.py` | `spec.md`, `.cursor/skills/verify-haystack/helpers/http`, `.cursor/skills/verify-haystack/helpers/live-origin`, `backend/tests/test_docs_contract.py` | `frontend/lib/locked-labels.ts` unless labels also change |
| `PeerRow` fields in `backend/app/main.py` | `backend/app/peer_metrics.py` (`ROW_KEYS`), `backend/app/screen.py`, `frontend/lib/sectorTable.ts` (`SectorRow`), `backend/tests/test_docs_contract.py`, `backend/tests/test_frontend_parity.py` | `LOCKED_LABELS` or `GET /contract` |
| Screen snapshot schema in `backend/app/screen.py` | `backend/data/sp*-oe-yield.json`, `frontend/public/screen/sp*-oe-yield.json`, `frontend/app/utils/screen-name.ts`, `frontend/app/utils/screen-snapshot.ts`, `frontend/lib/sectorTable.ts`, `frontend/app/screen/screen-model.ts` | `backend/app/metrics.py` (`LOCKED_LABELS`) |
| Workflow `name:` in `.github/workflows/*.yml` | `.github/workflows/main-red-issue.yml`, `.github/workflows/click-through-prod.yml`, `backend/tests/test_docs_contract.py`, `backend/tests/test_main_red_issue_guard.py` | Application runtime on Vercel or Render |
| DOM `data-testid` or copy in `frontend/app/` | `scripts/click-through/browser.cjs`, `scripts/click-through/click-through-faults.cjs`, `.cursor/skills/verify-haystack/SKILL.md`, `.cursor/skills/verify-haystack/helpers/http` | `backend/app/` or `backend/tests/` |
| Comment lint rules in `frontend/eslint.config.mjs` | `backend/tests/test_no_comments.py` (`COMMENT_POLICY` parity check) | Runtime code behavior |
| Backend ports, origin, or deploy config | `render.yaml`, `.github/workflows/deploy.yml`, `frontend/vercel.json`, Vercel `BACKEND_ORIGIN` env var, `frontend/lib/backendOrigin.ts`, `backend/tests/test_docs_contract.py` | Local `verify-haystack` ports (`3457` to `3464`, `8015` to `8022`) |

## Main-red issue close path

The `track` job in `.github/workflows/main-red-issue.yml` runs when a watched workflow on `main` concludes `failure`, `timed_out`, `startup_failure`, or `success` (excluding `pull_request` and `pull_request_target` events).

Close path:

- On `success`, the `track` job matches the open `main-red` issue by exact title (`main is red: <workflow name>`), posts the passing run URL, and closes the issue with `gh issue close`.
- If the open issue belongs to a different workflow or no matching issue is open, the job exits without changing any issue.

Use `Refs #N` on the fix PR, not `Closes #N` (see `.github/pull_request_template.md`), because closing on merge happens before the post-merge `main` run passes.

## Bombadil browser properties

`scripts/bombadil/spec.ts` and `scripts/bombadil/run.sh` run Bombadil `v0.9.0` headless against a local build on ports `3467` (frontend), `8023` (backend), and `8024` (egress sink). The backend starts with `HAYSTACK_PREFER_FIXTURE=1` and `HTTP_PROXY`/`HTTPS_PROXY` pointed at `scripts/bombadil/egress-sink.py`, so random ticker submits return fixture data and never call EDGAR, FRED, or the quote source. `.github/workflows/bombadil.yml` runs this suite on `pull_request` and `push` to `main` as the required `properties` check in ruleset `27903858` (#326, #359), skipping the browser run when no applicable paths change.

## Playwright boundary

Bombadil covers fixture-mode navigation, filters, and route invariants locally. `scripts/click-through/browser.cjs` keeps five Playwright scenarios that need live origins, live EDGAR requests, browser performance tracing, or dev-server inspection.

| Scenario or command | Workflow or caller | Why it stays in Playwright |
|---|---|---|
| `click-through prod` (`CLICK_MODE=prod`) | `.github/workflows/click-through-prod.yml` | Runs `runClickThrough` against live `https://longmuch.com` after `Deploy website` succeeds. Bombadil runs only against a local fixture build. |
| Live-EDGAR `preview` scenarios (`CLICK_MODE=preview`) | `.github/workflows/click-through.yml` via `scripts/click-through/click-through-gate.sh` | Runs scenarios outside `PREVIEW_EXCLUDED_SCENARIOS` (`home`, `analyze`, `sector`, `deep-link`, and `invalid-ticker`) with `HAYSTACK_PREFER_FIXTURE` unset to verify live EDGAR, FRED, and quote requests. Bombadil blocks outbound network access with `egress-sink.py`. |
| `perf-trace` (`analyze AAPL` trace mode) | `.github/workflows/perf-trace.yml` via `scripts/click-through/perf-trace-ci.sh` | Captures Chrome DevTools Protocol traces, `PerformanceObserver` long tasks, and Web Vitals under 4x CPU and 16 KB/s network throttling at `390x844` to gate on the 200 ms frame budget. Bombadil does not measure frame timings. |
| `check-issues` | `.cursor/skills/verify-haystack/helpers/doctor` and `helpers/http` | Inspects `<nextjs-portal>` shadow-DOM dev badges (`[data-next-badge]`) and console errors on a local `next dev` server. Bombadil runs a production `next start` build. |
| `snapshot` | `.cursor/skills/verify-haystack/SKILL.md` | Saves full-page PNG screenshots and `h1` text from a local server after `detectNextIssues` passes. Bombadil does not save screenshot artifacts. |
