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

type RawRun = Omit<BacktestSnapshot, "caveats" | "schema_version" | "generated_at" | "universe" | "universe_count"> & {
  yearly: Array<BacktestSnapshot["yearly"][number] & Record<string, unknown>>;
};
type RawBacktest = typeof rawBacktest & { no_debt?: { sector?: RawRun } };

const raw: RawBacktest = rawBacktest;

function toSnapshot(run: RawRun): BacktestSnapshot {
  return {
    schema_version: raw.schema_version,
    generated_at: raw.generated_at,
    universe: raw.universe,
    universe_count: raw.universe_count,
    first_rebalance_date: run.first_rebalance_date,
    last_rebalance_date: run.last_rebalance_date,
    hold_years: run.hold_years,
    excluded_years: run.excluded_years.map((item) => ({
      year: item.year,
      start_date: item.start_date,
      end_date: item.end_date,
      reason: item.reason,
    })),
    portfolio_cagr: run.portfolio_cagr,
    spy_cagr: run.spy_cagr,
    baseline_cagr: run.baseline_cagr,
    max_drawdown: run.max_drawdown,
    yearly: run.yearly.map((row) => ({
      year: row.year,
      start_date: row.start_date,
      end_date: row.end_date,
      portfolio_return: row.portfolio_return,
      spy_return: row.spy_return,
      baseline_return: row.baseline_return,
      beat_spy: row.beat_spy,
    })),
    caveats: raw.caveats,
  };
}

const snapshot = toSnapshot(raw as unknown as RawRun);
const noDebtRun = raw.no_debt?.sector;
const noDebtSnapshot = noDebtRun ? toSnapshot(noDebtRun) : undefined;

export default function BacktestPage() {
  return (
    <PageShell maxWidth="wide" textAlign="start">
      <p className="mb-6 text-role-caption text-subtle">
        <TextLink href="/">Back to LongMuch</TextLink>
        {" · "}
        <TextLink href="/sectors">Top by GICS sector</TextLink>
        {" · "}
        <TextLink href="/screen">S&amp;P 500 screen</TextLink>
      </p>
      <h1 className="text-role-display text-strong mb-4">
        Backtest growth of $1
      </h1>
      <p className="text-muted mb-6 text-role-caption sm:text-role-body">
        Precomputed April-rebalance growth of $1 for top GICS sector owner-earnings yield picks,
        SPY, and the all-eligible equal-weight baseline.
      </p>
      <BacktestView snapshot={snapshot} noDebtSnapshot={noDebtSnapshot} />
    </PageShell>
  );
}
