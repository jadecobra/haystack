# Backtest growth of $1 (#255)

`/backtest` renders a static precomputed annual backtest from `frontend/public/backtest/backtest-oe-yield.json` (synced from `backend/data/backtest-oe-yield.json`), showing growth of $1 for top GICS sector owner-earnings yield picks, SPY, and the all-eligible equal-weight baseline.

- **Counted years:** selectable years come from `yearly[].year` (`2012` through `2025` in the current snapshot). `excluded_years` (`2011`) are excluded from the picker.
- **Period window:** default window is the full counted period (`first_rebalance_date` to `last_rebalance_date`, 14 years). Minimum window is 3 counted years; shorter spans keep the previous valid window and show `data-testid="backtest-window-error"`.
- **Series & chart:** displays end value of $1 and window CAGR for picks (`data-testid="backtest-portfolio-end"`), baseline (`data-testid="backtest-baseline-end"`), and SPY (`data-testid="backtest-spy-end"`), an inline SVG growth-of-$1 chart (`svg[data-testid="backtest-chart"]`), beat-SPY years side stat (`data-testid="backtest-beat-spy"`), and survivorship/baseline caveats (`data-testid="backtest-caveats"`).

Proof: HTTP 200 for `/backtest`, the three end values and SVG chart present, changing the start year updates the end values, 0 console errors, and no horizontal overflow at desktop and 390px widths.
