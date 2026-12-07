export const MIN_BACKTEST_YEARS = 3;

export interface BacktestYearlyRow {
  year: number;
  start_date: string;
  end_date: string;
  portfolio_return: number;
  spy_return: number;
  baseline_return: number;
  beat_spy: boolean;
}

export interface BacktestExcludedYear {
  year: number;
  start_date: string;
  end_date: string;
  reason: string;
}

export interface BacktestSnapshot {
  schema_version: number;
  generated_at: string;
  universe: string;
  universe_count: number;
  first_rebalance_date: string;
  last_rebalance_date: string;
  hold_years: number;
  excluded_years: BacktestExcludedYear[];
  portfolio_cagr: number;
  spy_cagr: number;
  baseline_cagr: number;
  max_drawdown: {
    portfolio: number;
    spy: number;
    baseline: number;
  };
  yearly: BacktestYearlyRow[];
  caveats: string[];
}

export interface BacktestSeriesSummary {
  endValue: number;
  cagr: number;
}

export interface BacktestSeriesPoint {
  year: number | null;
  label: string;
  portfolio: number;
  spy: number;
  baseline: number;
}

export interface BacktestWindowSummary {
  startYear: number;
  endYear: number;
  startDate: string;
  endDate: string;
  yearsCount: number;
  beatSpyCount: number;
  isFullWindow: boolean;
  portfolio: BacktestSeriesSummary;
  spy: BacktestSeriesSummary;
  baseline: BacktestSeriesSummary;
  series: BacktestSeriesPoint[];
}

export type BacktestWindowResult =
  | { ok: true; window: BacktestWindowSummary }
  | { ok: false; error: string };

export function selectableBacktestYears(
  snapshot: Pick<BacktestSnapshot, "yearly" | "excluded_years">,
): number[] {
  const excluded = new Set(snapshot.excluded_years.map((item) => item.year));
  return snapshot.yearly.map((row) => row.year).filter((year) => !excluded.has(year));
}

export function computeBacktestWindow(
  yearly: BacktestYearlyRow[],
  startYear: number,
  endYear: number,
): BacktestWindowResult {
  if (yearly.length === 0) {
    return { ok: false, error: "No yearly backtest data is available." };
  }

  const startIndex = yearly.findIndex((row) => row.year === startYear);
  const endIndex = yearly.findIndex((row) => row.year === endYear);
  if (startIndex === -1 || endIndex === -1) {
    return { ok: false, error: "Selected year is not in the counted backtest window." };
  }

  if (startIndex > endIndex) {
    return {
      ok: false,
      error: `Pick at least ${MIN_BACKTEST_YEARS} counted years; keeping the previous window.`,
    };
  }

  const slice = yearly.slice(startIndex, endIndex + 1);
  if (slice.length < MIN_BACKTEST_YEARS) {
    return {
      ok: false,
      error: `Minimum window is ${MIN_BACKTEST_YEARS} counted years (selected ${slice.length}); keeping the previous window.`,
    };
  }

  let portfolioEnd = 1;
  let spyEnd = 1;
  let baselineEnd = 1;
  let beatSpyCount = 0;

  const series: BacktestSeriesPoint[] = [
    {
      year: null,
      label: slice[0].start_date,
      portfolio: 1,
      spy: 1,
      baseline: 1,
    },
  ];

  for (const row of slice) {
    portfolioEnd *= 1 + row.portfolio_return;
    spyEnd *= 1 + row.spy_return;
    baselineEnd *= 1 + row.baseline_return;
    if (row.beat_spy) {
      beatSpyCount += 1;
    }
    series.push({
      year: row.year,
      label: row.end_date,
      portfolio: portfolioEnd,
      spy: spyEnd,
      baseline: baselineEnd,
    });
  }

  const n = slice.length;
  return {
    ok: true,
    window: {
      startYear,
      endYear,
      startDate: slice[0].start_date,
      endDate: slice[slice.length - 1].end_date,
      yearsCount: n,
      beatSpyCount,
      isFullWindow: startIndex === 0 && endIndex === yearly.length - 1,
      portfolio: {
        endValue: portfolioEnd,
        cagr: Math.pow(portfolioEnd, 1 / n) - 1,
      },
      spy: {
        endValue: spyEnd,
        cagr: Math.pow(spyEnd, 1 / n) - 1,
      },
      baseline: {
        endValue: baselineEnd,
        cagr: Math.pow(baselineEnd, 1 / n) - 1,
      },
      series,
    },
  };
}
