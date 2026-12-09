# Sector comparison table (#43)

`/sector/{slug}` and the `/{TICKER}` section render from the daily screen snapshot (`sp1500-oe-yield`, falling back to `sp500-oe-yield`, then to the committed seed). `/sector/{slug}` and `/sectors` load it in Server Components (`frontend/app/utils/screen-snapshot.ts`) and send only the S&P 500 and S&P 1500 groups to the browser. The `/{TICKER}` section fetches `/api/screen/sp1500-oe-yield` in the browser after a GICS analyze succeeds. Rows are grouped by GICS from the S&P map and sorted by OE yield (blank-OE rows last, #52), with an `S&P 500` / `S&P 1500` scope toggle. Ticker-page tables cap at 40 and always keep the page's own row. Standalone `/sector/{slug}` pages are uncapped.

- **Columns:** Ticker, Name, OE yield, Payback (yrs), NI / equity, Debt / equity, FY. D/E folds in no-debt (#51): `0 (no debt)` only for debt_state zero, the ratio for positive debt, and `—` with a `title` tooltip for n/a (financials), unknown, or debt with equity <= 0 (`[data-testid="sector-de"]`).
- **Slug resolution:** a slug matches a sub-industry first, then a sector (`technology-hardware-storage-and-peripherals`, `information-technology`).
- **Ticker page:** the default group is the sub-industry. `[data-testid="sector-widen-link"]` widens to the sector, and `[data-testid="sector-page-link"]` opens the standalone page.
- **Clicks:** a row click (`[data-testid="sector-row-link"]`) goes to `/{TICKER}`.
- **Non-S&P tickers:** no table. The classification line is the SIC label with no link.
- **Coverage:** the screen run logs `column_coverage known/total ...`, and snapshot `meta.column_coverage` holds the same counts.
- **Top by GICS sector (`/sectors`):** lists one top name per GICS sector using the same conservative OE yield sort (`topByGicsSector`), with `[data-testid="sector-top-group-link"]` linking to `/sector/{slug}` and `[data-testid="sector-top-ticker-link"]` linking to `/{TICKER}`.

Proof: HTTP 200 for `/sector/{slug}` and `/sectors`, at least one row (11 GICS rows on `/sectors`), a click-through to `/{TICKER}` and `/sector/{slug}`, and 0 console errors.
