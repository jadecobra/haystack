import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, it } from "node:test";
import {
  MIN_BACKTEST_YEARS,
  computeBacktestWindow,
  selectableBacktestYears,
  type BacktestSnapshot,
  type BacktestYearlyRow,
} from "./backtestWindow.ts";

const snapshotPath = path.resolve(
  import.meta.dirname,
  "../public/backtest/backtest-oe-yield.json",
);
const snapshot = JSON.parse(fs.readFileSync(snapshotPath, "utf8")) as BacktestSnapshot;

const threeYearRows: BacktestYearlyRow[] = [
  {
    year: 2020,
    start_date: "2020-04-01",
    end_date: "2021-04-01",
    portfolio_return: 0.1,
    spy_return: 0.05,
    baseline_return: 0.08,
    beat_spy: true,
  },
  {
    year: 2021,
    start_date: "2021-04-01",
    end_date: "2022-04-01",
    portfolio_return: 0.2,
    spy_return: 0.1,
    baseline_return: 0.15,
    beat_spy: true,
  },
  {
    year: 2022,
    start_date: "2022-04-01",
    end_date: "2023-04-01",
    portfolio_return: -0.1,
    spy_return: -0.05,
    baseline_return: -0.08,
    beat_spy: false,
  },
];

describe("backtestWindow", () => {
  it("full-window CAGRs match snapshot portfolio_cagr, spy_cagr, and baseline_cagr within 0.01 pp", () => {
    const years = selectableBacktestYears(snapshot);
    const result = computeBacktestWindow(snapshot.yearly, years[0], years[years.length - 1]);
    assert.equal(result.ok, true);
    if (!result.ok) return;

    assert.equal(result.window.yearsCount, snapshot.hold_years);
    assert.equal(result.window.startDate, snapshot.first_rebalance_date);
    assert.equal(result.window.endDate, snapshot.last_rebalance_date);
    assert.equal(result.window.isFullWindow, true);

    assert.ok(Math.abs(result.window.portfolio.cagr - snapshot.portfolio_cagr) * 100 < 0.01);
    assert.ok(Math.abs(result.window.spy.cagr - snapshot.spy_cagr) * 100 < 0.01);
    assert.ok(Math.abs(result.window.baseline.cagr - snapshot.baseline_cagr) * 100 < 0.01);
  });

  it("matches hand-calculated end value and CAGR on a 3-year fixture", () => {
    const result = computeBacktestWindow(threeYearRows, 2020, 2022);
    assert.equal(result.ok, true);
    if (!result.ok) return;

    const expectedPortfolioEnd = 1.1 * 1.2 * 0.9;
    const expectedSpyEnd = 1.05 * 1.1 * 0.95;
    const expectedBaselineEnd = 1.08 * 1.15 * 0.92;

    assert.ok(Math.abs(result.window.portfolio.endValue - expectedPortfolioEnd) < 1e-12);
    assert.ok(Math.abs(result.window.spy.endValue - expectedSpyEnd) < 1e-12);
    assert.ok(Math.abs(result.window.baseline.endValue - expectedBaselineEnd) < 1e-12);

    assert.ok(
      Math.abs(result.window.portfolio.cagr - (Math.pow(expectedPortfolioEnd, 1 / 3) - 1)) < 1e-12,
    );
    assert.ok(Math.abs(result.window.spy.cagr - (Math.pow(expectedSpyEnd, 1 / 3) - 1)) < 1e-12);
    assert.ok(
      Math.abs(result.window.baseline.cagr - (Math.pow(expectedBaselineEnd, 1 / 3) - 1)) < 1e-12,
    );
    assert.equal(result.window.beatSpyCount, 2);
    assert.equal(result.window.series.length, 4);
    assert.equal(result.window.series[0].portfolio, 1);
  });

  it("excludes excluded_years from selectable years and rejects excluded years", () => {
    const years = selectableBacktestYears(snapshot);
    for (const excluded of snapshot.excluded_years) {
      assert.equal(years.includes(excluded.year), false);
      const res = computeBacktestWindow(snapshot.yearly, excluded.year, years[years.length - 1]);
      assert.equal(res.ok, false);
    }
  });

  it("rejects spans shorter than 3 counted years or reversed ranges", () => {
    assert.equal(MIN_BACKTEST_YEARS, 3);
    const twoYear = computeBacktestWindow(threeYearRows, 2020, 2021);
    assert.equal(twoYear.ok, false);

    const oneYear = computeBacktestWindow(threeYearRows, 2020, 2020);
    assert.equal(oneYear.ok, false);

    const reversed = computeBacktestWindow(threeYearRows, 2022, 2020);
    assert.equal(reversed.ok, false);
  });
});
