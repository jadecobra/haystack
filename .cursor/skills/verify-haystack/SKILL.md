---
name: verify-haystack
description: "Drive LongMuch / haystack Next.js web UI (ticker search, available annual 10-K metrics) plus FastAPI sidecar on isolated ports, or prove longmuch.com is shipped. Use when proving homepage Analyze, KPI/table rendering, GET /health, GET /analyze, or production title+/contract after merge, without attaching to :3000 or :8000."
---

# Verify haystack (LongMuch)

LongMuch (repo folder haystack) is a ticker search that is supposed to show available annual 10-K metrics. Primary surface is the Next.js 16 web UI. There is no login. Agent orchestrator `ao start` on :3000 is out of scope.

## Surfaces

- Primary (this skill): Next.js 16 App Router UI in `frontend/`. Homepage `frontend/app/page.tsx` is a client component: logo lockup (`/logo.svg`, alt `LongMuch`) plus a visually hidden `h1` LongMuch (wordmark lives in the SVG; no duplicate visible heading or "How much? How long?" subtitle paragraph). Text input placeholder `enter stock ticker e.g. AAPL`, button `Analyze`. On Analyze click the view enters `waiting` (skeleton table + static `Working…` status line); on success it becomes `ready` with the real table titled `Financial Metrics`. `frontend/app/layout.tsx` metadata title is `LongMuch - How much? How long?`.
- Secondary: FastAPI in `backend/app/main.py` — product endpoints GET `/health` and GET `/analyze/{ticker}` plus GET `/contract` (locked labels + `schema_version`). **Default analyze is live EDGAR**. Fixture mode only via CLI `uv run longmuch analyze TICKER --local`, or `HAYSTACK_PREFER_FIXTURE=1` on the **backend process**. The `?fixture=` query param is ignored. Curl-local env does not switch a running uvicorn. Verify HTTP prove uses live analyze by default; `VERIFY_FIXTURE=1` / `--fixture` runs CLI `--local`.
- Frontend `fetch('/api/analyze/${ticker}')` and `fetch('/api/contract')` on the Next origin. Prove those paths; do not document a 404 or mock KPI payload unless the live helper still returns one.
- The metrics table is client-rendered from the discriminated `View` (`waiting` skeleton or `ready` analyze JSON). SSR homepage HTML has no table. Do not treat leftover sample rows in docs as live proof.
- Playwright click-through lives in `scripts/click-through/`. Drive HTTP checks with curl against isolated origins. `scripts/click-through/browser.cjs` is the Playwright helper for the Analyze click; homepage SSR HTML is enough for the mandatory proof feature.
- `ao start` / agent-orchestrator.yaml port 3000 is out of scope.

## Isolation (hard rule)

- Dedicated ports only. Bind `127.0.0.1`. Never attach to existing 3000 (Next default / `ao start`) or 8000 (README uvicorn; other gym projects already listen there).
- `helpers/lib.sh` FORBIDDEN_FRONTEND_PORTS=`3000`, FORBIDDEN_BACKEND_PORTS=`8000`. Doctor refuses those ports and any listen PID this run did not start.
- One `next dev` per `frontend/` tree. Turbopack's `.next/dev/lock` is shared; a second isolated port still fails to acquire the lock.
- If `.current-run` doctor-passes, **reuse it**. Do not launch another frontend.
- If the lock is held by a prior verify frontend, run `helpers/cleanup` for that run, then launch. Do not kill listeners on 3000 or 8000.
- Snapshot whatever is on 3000/8000 before launch; leave those PIDs alone.

## Launch

From the haystack repo root:

```bash
.cursor/skills/verify-haystack/helpers/launch
```

What it does:

0. Reuses `.current-run` when doctor would pass. Otherwise, if `.next/dev/lock` is held by a prior verify frontend, cleans that run first.
1. Picks the first free frontend port in 3457-3464 and backend port in 8015-8022 (`lsof` listen check). Refuses 3000 and 8000.
2. Snapshots listeners on 3000 and 8000 for isolation proof. Does not touch those processes.
3. Restores the frontend toolchain when `frontend/node_modules/.bin/next` is missing (`helpers/ensure-frontend.py`). Runs `npm ci --ignore-scripts --no-audit --no-fund` in `scripts/click-through/` when `node_modules/playwright` is missing (same check as `click-through-gate.sh`; Chromium itself is not installed).
4. If `frontend/app/components/index.ts` is missing, writes a short barrel marked `verify-haystack scaffolding` so `page.tsx`'s `from './components'` compiles. Cleanup deletes that file if this run created it.
5. Syncs backend deps with `uv` in `backend/`.
6. Double-forks (`helpers/daemonize.py` plus setsid) so agent shells cannot reap the servers. Frontend: Next dev `--hostname 127.0.0.1 --port $FRONTEND_PORT` with CWD `frontend/`. Backend: uvicorn `app.main:app --host 127.0.0.1 --port $BACKEND_PORT` with CWD `backend/`.
7. Ready when GET `$FRONTEND_ORIGIN/` is HTTP 200 and HTML contains `LongMuch`. Backend ready when GET `$BACKEND_ORIGIN/health` is HTTP 200. If backend fails, launch still succeeds for homepage proof (`BACKEND_OK=0`) but API features must skip.
8. Records PIDs, PGIDs, origins in `/tmp/haystack-verify-$RUN_ID/run.env` and points `.cursor/skills/verify-haystack/.current-run` at that dir. Copies `run.env` and isolation snapshot into `artifacts/`.
9. Does **not** set `HAYSTACK_PREFER_FIXTURE` (live EDGAR default). Leaves servers up for browse; does not call cleanup.

Ready when the helper prints `verify-haystack launch ok` and `FRONTEND_ORIGIN=http://127.0.0.1:<port>`. Also prints `left up for browse: FRONTEND_ORIGIN=...` — run `helpers/cleanup` only when done.

## Doctor

Run before driving, and whenever anything looks off:

```bash
.cursor/skills/verify-haystack/helpers/doctor
```

Pass means: frontend port is not 3000, listen PID is one we started (or its descendant), GET `$FRONTEND_ORIGIN/` is HTTP 200, HTML contains `LongMuch`. If `BACKEND_OK=1`, backend port is not 8000, listen PID is ours, GET `$BACKEND_ORIGIN/health` is HTTP 200 with JSON `status=healthy` (live body also has a `message` field). Also runs `browser.cjs check-issues` on `/` and, when the backend is up, one ticker page (`/${DOCTOR_TICKER:-AAPL}`). A visible Next.js `1 Issue` / `N Issues` badge or a console `error` / `pageerror` (except "Failed to load resource") is **DOCTOR FAIL**. Missing Playwright/Chromium (`check-issues` exit 2, `next_issues_status=skipped-no-playwright`) is also **DOCTOR FAIL** unless `SKIP_NEXT_ISSUES_CHECK=1` skips the gate; a prove that ignores that gate is invalid. Fail means do not drive.

## Drive

Launch with this skill's helpers, then:

- Pure table logic (no server): `uv run longmuch analyze AAPL --local` (JSON on stdout; non-zero on incomplete rows). Also `uv run longmuch contract` and `uv run longmuch health --base $BACKEND_ORIGIN`.
- UI / HTTP path: the `helpers/http` commands below against isolated origins. Do not invent a parallel verify skill.

Use the skill helpers against the origins from `run.env`. Never curl `:3000` or `:8000`.

```bash
FEATURE=home-search .cursor/skills/verify-haystack/helpers/http home
FEATURE=analyze-results .cursor/skills/verify-haystack/helpers/http analyze-api AAPL
FEATURE=backend-health .cursor/skills/verify-haystack/helpers/http backend-health
FEATURE=backend-analyze .cursor/skills/verify-haystack/helpers/http backend-analyze AAPL
FEATURE=backend-contract .cursor/skills/verify-haystack/helpers/http backend-contract
FEATURE=empty-ticker .cursor/skills/verify-haystack/helpers/http empty-ticker
FEATURE=metrics-docs .cursor/skills/verify-haystack/helpers/http docs
FEATURE=share-preview .cursor/skills/verify-haystack/helpers/http share-preview AAPL
```

`share-preview` checks ticker HTML for `og:title`, `og:image`, `og:url`, `twitter:card=summary_large_image`, `twitter:image`, and `link rel=canonical` `https://longmuch.com/{TICKER}`. It then GETs the `og:image` URL (200, `image/png`, PNG IHDR 1200×630), checks `/{lowercase}` redirects 307/308 to `/{TICKER}` without following it, and checks `/ZZZZQ` still serves a 1200×630 PNG. `LIVE=1` or `ORIGIN=` runs the same checks off `run.env` (default live origin `https://longmuch.com`). Refuses port 3000.

`backend-analyze` GETs `/analyze/{ticker}` (**live EDGAR** by default). Fixture when `VERIFY_FIXTURE=1` or `helpers/http backend-analyze TICKER --fixture` / `--local` (CLI `--local`). Launch never sets `HAYSTACK_PREFER_FIXTURE`.

Optional browser (Analyze click / screenshot) **and required Next issues gate**. `browser.cjs snapshot|analyze|check-issues` fails if the Next.js Dev Tools badge shows a visible `1 Issue` / `N Issues` (`data-next-badge[data-error=true]`). `check-issues` also accepts path arguments (default `/`) and fails on console `error` / `pageerror` lines other than "Failed to load resource". A prove that ignores that badge is **invalid**. If Playwright/Chromium is missing, `snapshot`/`analyze` write `browser-skipped.txt` and exit 0 (HTTP proof still stands), but `check-issues` exits 2 (hard-flag: gate not run). Doctor checks `/` plus one ticker page when the backend is up; `helpers/http home` invokes `check-issues` on `/`.

```bash
FEATURE=home-search node scripts/click-through/browser.cjs snapshot
FEATURE=home-search node scripts/click-through/browser.cjs check-issues
FEATURE=analyze-results node scripts/click-through/browser.cjs analyze AAPL
```

### Stable handles (from `frontend/app/page.tsx` and `layout.tsx`)

- visually hidden `h1` text `LongMuch` (logo `alt` is also `LongMuch`; no visible duplicate wordmark)
- no page subtitle paragraph; tagline is in the SVG lockup; document title still `LongMuch - How much? How long?`
- `input[placeholder="enter stock ticker e.g. AAPL"]`
- `button` text `Analyze` (stays `Analyze` while waiting; static `Working…` status line, no elapsed clock); disabled when waiting or ticker is blank, so it is disabled on the empty SSR homepage. Playwright scripts driving `/` must confirm client hydration binds the controlled input (`button:not([disabled])` after filling) before clicking `Analyze` rather than racing `domcontentloaded` or relying on `networkidle`.
- footer `All available annual 10-K years. No login. No ads. No bloat.` plus `nav[data-testid="site-nav"]` (`How metrics are calculated` → `/docs`, then `OE Comparison:` `S&P` → `/screen` and 11 `/sector/<slug>` links), `© 2026 JadeCobra LLC`, and the maker line (`data-testid="maker-line"`) from PageShell
- `/screen` ranked OE-yield table with `data-testid="screen-index-toggle"` (`S&P 500` / `S&P 400` / `S&P 600` / `S&P 1500`, all sliced from the `sp1500-oe-yield` snapshot with `sp500-oe-yield` as fallback; not live) and a plain-language summary paragraph (`data-testid="screen-summary"`) above the table following the active index and filters. `/screen`, `/sectors`, and `/sector/{slug}` load the snapshot in Server Components and stream the table into SSR HTML behind a Suspense loading state (`screen-wait-status`, `sector-top-loading`, `sector-table-loading`); index, No debt, scope, and sort toggles filter in the browser with no `/api/screen` fetch
- `/sectors` top-per-GICS-sector table (`data-testid="sector-top-table"`) with `data-testid="sector-top-group-link"` (`/sector/{slug}`) and `data-testid="sector-top-ticker-link"` (`/{TICKER}`), using the same conservative OE yield sort and `S&P 500` / `S&P 1500` toggle as `/sector/{slug}`
- `/backtest` growth-of-$1 page from `frontend/public/backtest/backtest-oe-yield.json` with `data-testid="backtest-start-year"`, `data-testid="backtest-end-year"`, `data-testid="backtest-portfolio-end"`, `data-testid="backtest-baseline-end"`, `data-testid="backtest-spy-end"`, `svg[data-testid="backtest-chart"]`, and `data-testid="backtest-caveats"`
- `/screen` `button[data-testid="screen-debt-toggle"]` text `No debt` (`aria-pressed`); on syncs `?debt=none` and shows only `debt_state=zero` rows (`n/a` and `unknown` stay excluded). Caveat `data-testid="screen-debt-caveat"`: `debt-free per reported XBRL; N unknown excluded; financials excluded`
- `/docs` SSR: `h1` `How metrics are calculated`; all 40 `LOCKED_LABELS` strings in contract order
- After `ready`: table `h2` includes ticker plus EDGAR `entityName` when present (e.g. `AAPL · Apple Inc.`) and `Financial Metrics`; rows use Owner Earnings labels (schema 9) with six group headers from `groups`. Company name is not in the logo header. A plain-language ticker summary (`data-testid="ticker-summary"`) appears above the table with conservative OE yield, merged payback, OE/share trend, and data gaps (or `oe_note` when OE cannot be computed); nothing is shown in the waiting state. When analyze returns `classification`, a line under the heading (`data-testid="classification"`) shows the scheme badge (`GICS`, `ICB`, or `SEC SIC`) and plain text label (no `/screen?sector=` link). Visible link text `Source: SEC filings` (`data-testid="sec-source-link"`) points at the SEC EDGAR company browse URL (CIK from analyze when present, otherwise the ticker).
- When analyze returns `peers`, `section[data-testid="peers-section"]` renders a sortable comparison table (`tr[data-testid="peer-row"]`) across GICS (`sub_industry` / `industry_group`), ICB (`icb` / `icb_sector`), or SEC SIC (`sic` / `sic3`) bases, falling back to `a[data-testid="peer-link"]` for legacy payloads without `rows`. Peer clicks remount the page (`key={symbol}`) and re-analyze.
- `/screen?sector=` filters rows to that GICS sector and shows `data-testid="screen-sector-filter"` (`Sector: … · clear`; Financials adds a note that they are left out of the No debt view). `/screen?sic=` keeps rows whose SIC matches (`data-testid="screen-sic-filter"`, `Industry: … (SIC …) · clear`), matching on each row's `sic` and resolving names from snapshot `sic_names` only (`Industry: SIC …` when the name is missing).
- Ticker HTML sets canonical `https://longmuch.com/{TICKER}`, `og:url`, `twitter:card` `summary_large_image`, and a 1200×630 PNG from `opengraph-image` (Twitter image falls back to that file). `/{lowercase}` permanently redirects to `/{TICKER}`.
- While `waiting`: same DataTable chrome (`table[aria-busy="true"]`, also on the `/screen` Suspense fallback) with group headers from `/api/contract` (or cached groups), year headers from last-known years or five `…` placeholders, metric cells showing staggered `.lm-skeleton-bar` shimmer skeleton bars with `sr-only` `—` fallbacks (revealing with `.lm-cell-reveal` on ready); `h2` may be ticker-only (`AAPL Financial Metrics`); status line shows an indeterminate `<progress aria-label="Loading" className="lm-spinner">` spinner beside static `Working…` with no elapsed clock (no timer-faked pipeline stages); no `Analyzing...` button label
- Document title `LongMuch - How much? How long?` (layout metadata)
- Next API path `/api/analyze/:ticker` (proxies to FastAPI; prove HTTP 200 with locked metric labels from `/contract`)
- Next API path `/api/contract` (proxies to FastAPI GET `/contract`)
- FastAPI GET `/health`, GET `/analyze/{ticker}` (live EDGAR default; fixture via `HAYSTACK_PREFER_FIXTURE` or CLI `--local` only), GET `/contract` on the backend origin only

## Evidence

Write under `.cursor/skills/verify-haystack/artifacts/` (survives cleanup). Per feature, capture:

- HTTP status of the user-facing request
- HTML or JSON snapshot
- title / h1 / placeholder / Analyze button text
- Screenshot when `browser.cjs` can launch Chromium

Proof standards:

- Exercise the real user path (browser or HTTP to the Next page). Do not treat `unittest` `TestClient` as the only proof of `/health`.
- Capture the action and the resulting HTML, not only the final screen.
- Homepage GET has no side effects (no writes, no EDGAR).
- Default backend analyze is **live EDGAR**. Fixture/mocks only when explicitly requested (CLI `--local`, `VERIFY_FIXTURE=1` / helper `--fixture` via CLI, or backend-process `HAYSTACK_PREFER_FIXTURE=1`). The `?fixture=` query is ignored. The table appears only after client `data` is set; SSR `/` has no metric rows.
- **Next issues badge:** if the page shows a visible Next.js `1 Issue` / `N Issues` badge, prove **fails**. Ignoring that badge is invalid. Detect via Playwright (`scripts/click-through/browser.cjs check-issues`); SSR/curl cannot see it.
- **Live origin (ship).** Isolated doctor on 3457–3464 / 8015–8022 is not production. Merged `main` is git, not runtime. A green **Deploy website** / `deploy-frontend` job is not ship. Vercel HTML and Render `/contract` deploy independently. Do not tell the user the job is done until `helpers/live-origin` passes: public HTML `<title>` is `LongMuch - How much? How long?` (no `Create Next App`) **and** `GET {LIVE_API}/contract` `schema_version` matches `uv run longmuch contract` from this checkout. Frontend 200 with an `h1` of LongMuch is not enough. If the API host is asleep or still on an old schema, that is a failed ship. Deploy or wake `longmuch-api`, then re-run the gate. Defaults: `LIVE_WEB=https://longmuch.com`, `LIVE_API=https://longmuch-api.onrender.com`. It also requires `LIVE_WWW=https://www.longmuch.com` `/` and `/AAPL?x=1` to answer 301/308 with `location` on the apex, same path and query (Vercel project-domain redirect; `LIVE_WWW=` skips). GitHub job `prove-live` after `deploy-frontend` is the same check. Do not treat isolated `helpers/http home` as that gate.

Feature recipes: `features/README.md` and one file per feature.

## Leave-up / browse mode (default) + Cleanup (opt-in)

After launch / prove, **servers stay up** so Jacob can open `FRONTEND_ORIGIN` in a browser. Do **not** run cleanup unless the user/agent explicitly asks. Launch prints `left up for browse: FRONTEND_ORIGIN=...` and reminds that cleanup is opt-in.

```bash
.cursor/skills/verify-haystack/helpers/cleanup
```

`helpers/cleanup` is **optional**. When requested, it kills only the process groups / PIDs this launch recorded. Refuses to kill anything listening on 3000/8000. Removes `/tmp/haystack-verify-$RUN_ID` and the scaffolding barrel if this run created it. Never deletes `artifacts/`. Never kills whatever is on 3000/8000 that we did not start. Isolated ports only — never touch 3000/8000.

## Helpers

All under `.cursor/skills/verify-haystack/helpers/`, executable. Invocations:

- `helpers/launch` — isolated frontend + backend
- `helpers/doctor` — read-only health plus isolation gate
- `helpers/http home|analyze-api|backend-health|backend-analyze|backend-contract|empty-ticker|docs|screen|share-preview` — curl against isolated origins (`share-preview` also accepts `LIVE=1` or `ORIGIN=`)
- `helpers/live-origin` — production ship gate (longmuch.com title + www→apex 308 + Render `/contract` vs local schema)
- `node scripts/click-through/browser.cjs snapshot|analyze` — optional Playwright vs `$FRONTEND_ORIGIN` only
- `helpers/cleanup` — **optional** teardown of our instance (leave-up is the default after prove)
- `node scripts/click-through/browser.cjs check-issues [path...]` — fail if Next.js shows a visible Issues badge or a console error (default path `/`)
- `python3 helpers/ensure-frontend.py` — restore Next toolchain if `node_modules` is missing (called by launch)

`helpers/lib.sh`, `helpers/launch.py`, `helpers/ensure-frontend.py`, and `helpers/daemonize.py` are internals used by the scripts above.

## Maintenance

Keep the map honest with `/maintain-verification-skill` as the UI changes.

If an implementation alters copy, placeholders, locked labels, schema version, contract fields, or adds or changes loading states, animations, or accessibility semantics (`aria-busy`, focus, contrast) that helpers grep or render, update `helpers/http`, `scripts/click-through/browser.cjs` assertions across every affected route, Stable handles above, and the matching `features/*.md` **in that same change**. Do not wait for `/verify-haystack` to discover drift.
