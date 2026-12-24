## LongMuch product spec

Reference for what the running product does. The locked table is `LOCKED_LABELS` and `SCHEMA_VERSION` in `backend/app/metrics.py` (`GET /contract`). This file explains owner earnings and the intended rows. If this file and `/contract` disagree, `/contract` wins.

### 1. Goal

Users type a ticker and see available annual years of ratios and per-share metrics derived from SEC 10-K facts.

### 2. Behavior

**Input.** One ticker field and Analyze (or Enter). Invalid tickers return HTTP 400.

**Sources.**

- SEC companyfacts JSON (US-GAAP FY series tied to 10-K), every mapped annual year (newest-first). Not a per-filing XBRL instance parse.
- **Fiscal-year labels** come from each 10-K's own period end, not the filer's `fy` (DocumentFiscalYearFocus), which filers sometimes tag wrong (STX fy=2027 for the year ended 2025-06-27; FRT fy=2024 for 2025-12-31). Label = calendar year of the period end. 52/53-week convention: a year ending in the first 7 days of January (e.g. 2026-01-03) is the prior year's FY. Early ends in other months keep the end year (STX 2026-07-03 → FY2026, AAPL 2025-09-27 → FY2025). Retailers whose year ends in late January or early February show the end year (HD year ended 2026-02-01 → FY2026), even where the company calls it "fiscal 2025".
- **Transition periods (10-KT).** After a fiscal year-end change, a 10-KT covers the short stub between the old and new year-ends (FERG: 2025-08-01 → 2025-12-31). A stub is never shown as a fiscal year. Any 10-KT fact that ends after the filing's latest full-year (300–380 day) period is dropped from annual selection. The 10-KT's full-year comparatives are kept and labelled by their own period end. The first full year on the new year-end is its own FY when its 10-K arrives. ADM 2012, GPN 2016, LHX 2019 and MOS 2013 follow the same rule.
- **Predecessor filings (8-K12B successors).** Predecessor facts merge in filing by filing (deduped on accession + period), so a predecessor 10-K keeps its own current year even when the successor repeats that period as a comparative.
- **Multi-class issuers (#53).** SEC companyfacts omits dimensional (per-class) XBRL facts, so issuers that tag share counts only per class of stock have no share count there. For issuers in `backend/data/share_classes.json` (BRK.B, V, BKR, ERIE, STZ), per-class counts are read from each 10-K's own XBRL instance (EDGAR submissions → accession → instance) by `longmuch share-classes-refresh` into `backend/data/share_class_counts.json` (accession provenance; refreshed by the nightly screen job; never fetched at request time). Shares are traded-class equivalents. The first choice is the traded class's diluted weighted-average count. Other classes are added at their per-class basic count (else their cover count) × ratio, unless the filer's diluted count is already as-converted (`true`, or `auto`: true when diluted ≥ basic traded + converted others, so not in anti-dilutive loss years). With no diluted count, use the dei cover-page counts per class × ratio. Every ratio cites the filing. A class without a ratio leaves the year blank with the reason. These counts only fill years companyfacts left blank.
- **Post-filing stock splits (#139).** Post-filing splits are fetched via a fallback chain — Yahoo `query1`, then Yahoo `query2` (`events=splits`, normalizing dotted tickers like `BRK.B` → `BRK-B`), then CNBC `EventData` (`split_ex_date`, `split_factor`, excluding future splits beyond three days out) — cached 24h on disk per ticker and fail-soft to stale cache or no adjustment. Each statement year carries a per-year `shares_basis_date` reflecting its share count's own filing or restatement date in `companyfacts` (or the 10-K cover date for `share_classes`), so non-restating 10-Qs do not suppress splits after the 10-K. Only splits with an ex-date strictly after `shares_basis_date` apply; once a subsequent filing restates on the new basis, `companyfacts` restatements keep being handled by the basis-jump logic without double-adjusting. For applicable post-filing splits, statement `shares` are multiplied by the combined split ratio and any reported `dividends_per_share` override is divided by it, leaving dollar totals unchanged.
- FRED series DGS30 (30-year Treasury).
- Previous close from Yahoo, then NASDAQ. The same last close is used for every year column in rows that divide by Last Close Price, and in the price-multiple rows that divide that close by a per-share figure.

**Net tangible asset value.** Book equity after subtracting goodwill, other intangible assets, and preferred stock.

```
NTAV = StockholdersEquity − Goodwill − IntangibleAssetsNetExcludingGoodwill − PreferredStockValue
NTAV per share = NTAV ÷ the same share count as Equity per Share
```

Each of Goodwill, IntangibleAssetsNetExcludingGoodwill, and PreferredStockValue is 0 when that tag is absent for the year. The analyze message names the year and the missing tag. If StockholdersEquity is absent, that year is blank and the message names StockholdersEquity. A negative NTAV is shown as negative. The row `Net Tangible Asset Value per Share / Last Close Price` divides that per-share value by the same last close as the other yield rows.

**Price multiples.** Last close divided by owner earnings, cash, net income, equity, assets, and revenue, each already on a per-share basis. Net income per share is the EPS denominator. A missing price or a missing or zero denominator leaves the cell blank. These rows do not change owner-earnings yield.

**Owner earnings.** Cash after maintenance reinvestment, before allocation. Internal field name is `owner_earnings`.

```
OE = OCF − min(|capex|, D&A)
```

OCF is the reported operating-cash tag when present. If missing: `ΔCash − CFI − CFF − FX` (FX = 0 if absent). If still missing: `NI + D&A − ΔNWC` using AR / inventory / AP pairs that exist in both the year and the prior year. Do not use NI + D&A with no working-capital pair. Capex is PPE (or the combined PPE+intangibles tag if present), plus capitalized software, without double-counting ProductiveAssets on top of PPE. If OCF cannot be resolved, or both capex and D&A are missing, owner earnings is null.

**Table rows.** Exact strings from `LOCKED_LABELS` (CI fails if this list diverges). Groups from `LOCKED_GROUPS` / `GET /contract` `groups`:

- Owner Earnings / Last Close Price
- Cash per Share / Last Close Price
- Dividends per Share / Last Close Price
- Net Income per Share / Last Close Price
- Equity per Share / Last Close Price
- Net Tangible Asset Value per Share / Last Close Price
- Assets per Share / Last Close Price
- Revenue per Share / Last Close Price
- Last Close Price / Owner Earnings per Share
- Last Close Price / Cash per Share
- Last Close Price / Net Income per Share
- Last Close Price / Equity per Share
- Last Close Price / Assets per Share
- Last Close Price / Revenue per Share
- Net Income / Equity
- Net Income / Assets
- Net Income / Revenue
- Net Income / Total Liabilities
- Net Income / Debt
- Owner Earnings / Equity
- Owner Earnings / Assets
- Owner Earnings / Revenue
- Owner Earnings / Total Liabilities
- Owner Earnings / Debt
- Dividends / Equity
- Dividends / Owner Earnings
- Dividends / Net Income
- Owner Earnings per Share
- Cash per Share
- Dividends per Share
- Net Income per Share
- Equity per Share
- Net Tangible Asset Value per Share
- Assets per Share
- Revenue per Share
- Liabilities per Share
- Debt per Share
- Shares Outstanding
- 30 Year Treasury (DGS30)
- Owner Earnings / 30 Year Treasury per Share

**UI.** Next.js App Router pages: `/` and `/{ticker}` (ticker, previous close when present, plain-language ticker summary with conservative OE yield, merged payback, OE/share trend, and data gaps or `oe_note`, classification badge for `GICS` / `ICB` / `SEC SIC`, one metric×year table with six group header rows from `groups`, sortable peers comparison table, and GICS sector table for S&P 1500 names, each group and both peer tables a collapsible section that starts closed, with Expand all / Collapse all and the open sections in `?open=`, plus `/{ticker}/opengraph-image`), `/screen` (ranked OE-yield screen with S&P 500 / 400 / 600 / 1500 index toggle, `?debt=none`, `?sector=`, and `?sic=` filters, and a plain-language screen summary above the table), `/sector/[slug]`, and `/docs`. No KPI cards. No charts.

**S&P 1500 and S&P 500 screen snapshots.** `sp1500-oe-yield.json` covers S&P 1500 constituents (with `sp500-oe-yield.json` sliced from it). Every mapped ticker gets a row when SEC has annual 10-K facts and a previous close exists. OE yield, NI margin, and payback are stored as the up-to-five-year average and also as the latest fiscal year. The tables show the conservative pair: the lower yield, the lower margin, and the longer payback (a non-positive latest owner earnings per share blanks payback), labeled `latest` or `Ny avg`. The average fields stay on the row. When owner earnings per share can't be computed, the row stays with a blank OE yield, OE/share and payback, and `oe_note` gives the reason: no operating cash flow with capex or D&A (common for banks and insurers), no undimensioned share count (multi-class issuers), or a scale error (|yield| > 100%). NI/equity and debt/equity still fill. Blank-OE rows rank last. Tickers without facts or price go to `excluded[]` with a reason. `count` is rows, `ranked` is rows with an OE yield, and `skipped` is `len(excluded)`. Snapshots carry `sic_names` from `sic_peers.json` for `/screen?sic=`.

**Peers (#54, #55, #56, #89).** Ticker `classification` uses three tiers: S&P 1500 GICS (`backend/data/sp1500_map.json`), US exchange-listed NASDAQ ICB (`backend/data/us_taxonomy.json`), then SEC SIC (`backend/data/sic_peers.json`). `analyze.peers` uses three tiers: S&P 1500 GICS (`gics`, widening from sub-industry to sector when fewer than 5 peers clear the $10M annual revenue floor), NASDAQ ICB (`icb`, widening to `icb_sector`), then SEC 4-digit `sic` (widening to 3-digit `sic3`). Non-S&P peer comparison rows come from `backend/data/peer_metrics.json`, refreshed monthly by `sic-peers.yml` (PR only on change, no auto-merge); pages never fetch SEC for peers. S&P 1500 GICS peer tables (`SectorTable` and `/sector/[slug]`) render separately from `sp1500_map.json` and the screen snapshots.

### 3. Stack

- Backend: Python FastAPI (`GET /health`, `/analyze/{ticker}`, `/contract`, `/screen/{screen_name}`, `POST /screen/{screen_name}/rebuild`).
- Frontend: Next.js; `/api/analyze/{ticker}`, `/api/contract`, and `/api/screen/[screen]` proxy to the API (with committed `frontend/public/screen/*.json` fallback for `/api/screen/[screen]`).
- Cache: process memory and `backend/.cache/` files. No Postgres, DynamoDB, or Redis.
- Deploy: Next.js on Vercel; API on Render (`render.yaml`). GitHub Actions on `main`.

### 4. Tests

Unit and integration tests cover parsing, owner earnings, metric rows, and API status codes. Schema bumps change `SCHEMA_VERSION` and verify-haystack contract recipes together.
