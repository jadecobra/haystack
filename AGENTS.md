# Haystack (LongMuch)

LongMuch computes annual SEC 10-K metrics, owner earnings yields, and peer tables with no login or database. The repository is `haystack`, the web product is LongMuch (`longmuch.com`), the Python CLI is `longmuch`, the Next.js app is `longmuch-web`, and `HAYSTACK_BACKEND_ORIGIN` is the legacy fallback env var for `BACKEND_ORIGIN`.

## Where things live

- `backend/app/` holds the FastAPI API (`main.py`), CLI (`cli.py`), EDGAR mapper (`edgar.py`), locked contract (`metrics.py`), and screen or peer builders.
- `backend/data/` holds committed factory rules and generated JSON snapshots.
- `backend/tests/` holds pytest suites for EDGAR parsing, metric math, contracts, and comment linting.
- `frontend/app/` holds Next.js App Router pages (`/`, `/[ticker]`, `/screen`, `/sector/[slug]`, `/docs`) and API proxies under `api/`.
- `frontend/lib/` holds pure TypeScript helpers, static label copies, and `node:test` suites.
- `frontend/public/screen/` holds copies of `sp500-oe-yield.json` and `sp1500-oe-yield.json` for API fallback and OG metadata.
- `docs/CONTEXT.md` maps data ownership and change impact across the repo and workflows.
- `docs/adr/` holds accepted architecture decision records.
- `.github/workflows/` defines CI, Vercel and Render deploys, click-through checks, and scheduled data refreshes.
- `scripts/dev` starts, checks (`doctor`), and stops (`stop`) the isolated local dev servers on ports `3457-3464` (frontend) and `8015-8022` (backend) by wrapping `.cursor/skills/verify-haystack/helpers/`.
- `scripts/click-through/` holds Playwright suites run in PR CI and post-deploy checks.
- `.cursor/skills/verify-haystack/` holds the isolated local verification harness (`launch`, `doctor`, `http`, `live-origin`).
- `.agents/skills/pr-issue/` holds the GitHub issue and PR workflow skill (symlinked from `.cursor/skills/pr-issue`).
- `scripts/bin/gh` and `scripts/gh_template_check.py` enforce `.github/` issue and PR templates locally.
- `.agents/hooks.json` and `scripts/guard_gh_wrapper.py` block bare `gh` calls for `pr`/`issue` `create`/`edit` in Antigravity (and support Claude Code `PreToolUse` `Bash` payloads when configured in local `.claude/settings.json`, which is gitignored).
- `.githooks/pre-push` runs `scripts/check_pr_base.sh` on branch pushes when enabled per clone with `git config core.hooksPath .githooks`.

## Commands

- Start local dev servers on isolated ports (`3457-3464` / `8015-8022`) with `scripts/dev`, verify with `scripts/dev doctor`, and stop with `scripts/dev stop`. Do not bind `:3000` or `:8000`.
- Run backend tests and lint with `cd backend && uv run pytest tests/ && uv run ruff check .`.
- Run frontend tests, build, and lint with `cd frontend && pnpm test && BACKEND_ORIGIN=https://example.invalid pnpm run build && pnpm run lint`.
- Print the locked metric contract with `uv run longmuch contract`.
- Run local fixture analysis with `uv run longmuch analyze AAPL --local`.
- Run Bombadil browser property tests in fixture mode with `bash scripts/bombadil/run.sh`.

## Where to go next

- Read [spec.md](spec.md) for product behavior, SEC rules, and the 40 locked metric labels.
- Read [docs/PRINCIPLES.md](docs/PRINCIPLES.md) for how we investigate failures and track codebase-wide patterns.
- Read [docs/CONTEXT.md](docs/CONTEXT.md) before changing schemas, workflows, snapshots, or UI selectors.
- Read [docs/adr/](docs/adr/) for post-filing splits and NASDAQ ICB taxonomy decisions.
- Read [.cursor/skills/verify-haystack/SKILL.md](.cursor/skills/verify-haystack/SKILL.md) before driving isolated dev servers or `live-origin`.
- Read [.agents/skills/pr-issue/SKILL.md](.agents/skills/pr-issue/SKILL.md) before opening or editing GitHub issues and pull requests.
