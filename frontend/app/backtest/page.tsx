import type { Metadata } from "next";
import rawBacktest from "@/public/backtest/backtest-oe-yield.json";
import type { BacktestSnapshot } from "@/lib/backtestWindow";
import { PageShell, TextLink } from "../components";
import { BacktestView } from "./backtest-view";

export const metadata: Metadata = {
  title: "Backtest growth of $1 · S&P owner-earnings yield - LongMuch",
  description:
    "Precomputed annual backtest showing growth of $1 for top-ranked GICS sector owner-earnings yield picks, SPY, and the all-eligible equal-weight baseline.",
};

const snapshot: BacktestSnapshot = {
  schema_version: rawBacktest.schema_version,
  generated_at: rawBacktest.generated_at,
  universe: rawBacktest.universe,
  universe_count: rawBacktest.universe_count,
  first_rebalance_date: rawBacktest.first_rebalance_date,
  last_rebalance_date: rawBacktest.last_rebalance_date,
  hold_years: rawBacktest.hold_years,
  excluded_years: rawBacktest.excluded_years.map((item) => ({
    year: item.year,
    start_date: item.start_date,
    end_date: item.end_date,
    reason: item.reason,
  })),
  portfolio_cagr: rawBacktest.portfolio_cagr,
  spy_cagr: rawBacktest.spy_cagr,
  baseline_cagr: rawBacktest.baseline_cagr,
  max_drawdown: rawBacktest.max_drawdown,
  yearly: rawBacktest.yearly.map((row) => ({
    year: row.year,
    start_date: row.start_date,
    end_date: row.end_date,
    portfolio_return: row.portfolio_return,
    spy_return: row.spy_return,
    baseline_return: row.baseline_return,
    beat_spy: row.beat_spy,
  })),
  caveats: rawBacktest.caveats,
};

export default function BacktestPage() {
  return (
    <PageShell maxWidth="wide" textAlign="start">
      <p className="mb-6 text-sm text-zinc-500">
        <TextLink href="/">Back to LongMuch</TextLink>
        {" · "}
        <TextLink href="/sectors">Top by GICS sector</TextLink>
        {" · "}
        <TextLink href="/screen">S&amp;P 500 screen</TextLink>
      </p>
      <h1 className="text-3xl sm:text-5xl font-bold tracking-tighter mb-4">
        Backtest growth of $1
      </h1>
      <p className="text-zinc-400 mb-6 text-sm sm:text-base">
        Precomputed April-rebalance growth of $1 for top GICS sector owner-earnings yield picks,
        SPY, and the all-eligible equal-weight baseline.
      </p>
      <BacktestView snapshot={snapshot} />
    </PageShell>
  );
}
