"use client";

import { useId, useState } from "react";
import { Button, Card } from "../components";
import {
  computeBacktestWindow,
  selectableBacktestYears,
  type BacktestSeriesPoint,
  type BacktestSnapshot,
  type BacktestWindowSummary,
} from "@/lib/backtestWindow";

function fmtDollars(value: number): string {
  return `$${value.toFixed(2)}`;
}

function fmtPct(value: number): string {
  return `${(value * 100).toFixed(2)}%`;
}

function niceMaxY(maxVal: number): number {
  if (maxVal <= 2) return 2;
  if (maxVal <= 5) return Math.ceil(maxVal);
  if (maxVal <= 20) return Math.ceil(maxVal / 2) * 2;
  return Math.ceil(maxVal / 5) * 5;
}

function GrowthChart({ series }: { series: BacktestSeriesPoint[] }) {
  const width = 720;
  const height = 300;
  const padLeft = 52;
  const padRight = 20;
  const padTop = 20;
  const padBottom = 38;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;

  const maxRaw = Math.max(
    1,
    ...series.flatMap((point) => [point.portfolio, point.spy, point.baseline]),
  );
  const maxY = niceMaxY(maxRaw * 1.05);
  const minY = 0;

  const xForIndex = (idx: number): number => {
    if (series.length <= 1) return padLeft;
    return padLeft + (idx / (series.length - 1)) * plotW;
  };

  const yForValue = (val: number): number => {
    const ratio = (val - minY) / (maxY - minY);
    return padTop + plotH - ratio * plotH;
  };

  const buildPoints = (pick: (p: BacktestSeriesPoint) => number): string =>
    series
      .map((point, idx) => `${xForIndex(idx).toFixed(1)},${yForValue(pick(point)).toFixed(1)}`)
      .join(" ");

  const yTicks = [0, 0.25, 0.5, 0.75, 1].map((t) => minY + t * (maxY - minY));
  const xIndices =
    series.length <= 2
      ? series.map((_, idx) => idx)
      : [0, Math.floor((series.length - 1) / 2), series.length - 1];

  return (
    <svg
      viewBox={`0 0 ${width} ${height}`}
      role="img"
      aria-label="Growth of $1 chart for picks, baseline, and SPY"
      data-testid="backtest-chart"
      className="w-full h-auto block"
    >
      {yTicks.map((tick) => {
        const y = yForValue(tick);
        return (
          <g key={tick}>
            <line
              x1={padLeft}
              y1={y}
              x2={width - padRight}
              y2={y}
              stroke="var(--lm-edge)"
              strokeWidth={1}
            />
            <text
              x={padLeft - 8}
              y={y + 4}
              textAnchor="end"
              fill="var(--lm-muted)"
              fontSize="11"
              fontFamily="var(--font-geist-mono), monospace"
            >
              ${tick.toFixed(tick >= 10 ? 0 : 1)}
            </text>
          </g>
        );
      })}

      {xIndices.map((idx) => {
        const point = series[idx];
        const x = xForIndex(idx);
        const anchor = idx === 0 ? "start" : idx === series.length - 1 ? "end" : "middle";
        return (
          <text
            key={`${idx}-${point.label}`}
            x={x}
            y={height - 10}
            textAnchor={anchor}
            fill="var(--lm-muted)"
            fontSize="11"
            fontFamily="var(--font-geist-mono), monospace"
          >
            {point.label}
          </text>
        );
      })}

      <polyline
        fill="none"
        stroke="var(--lm-muted)"
        strokeWidth={2}
        strokeDasharray="6 4"
        points={buildPoints((p) => p.spy)}
      />
      <polyline
        fill="none"
        stroke="var(--lm-chart-baseline)"
        strokeWidth={2.2}
        points={buildPoints((p) => p.baseline)}
      />
      <polyline
        fill="none"
        stroke="var(--lm-text-strong)"
        strokeWidth={2.6}
        points={buildPoints((p) => p.portfolio)}
      />
    </svg>
  );
}

export function BacktestView({
  snapshot: allSnapshot,
  noDebtSnapshot,
}: {
  snapshot: BacktestSnapshot;
  noDebtSnapshot?: BacktestSnapshot;
}) {
  const noDebtId = useId();
  const [noDebt, setNoDebt] = useState(false);
  const snapshot = noDebt && noDebtSnapshot ? noDebtSnapshot : allSnapshot;
  return (
    <div className="space-y-6">
      {noDebtSnapshot && (
        <label
          htmlFor={noDebtId}
          className="inline-flex min-h-6 min-w-6 cursor-pointer items-center gap-2 text-role-caption text-body"
        >
          <input
            id={noDebtId}
            type="checkbox"
            data-testid="backtest-no-debt"
            checked={noDebt}
            onChange={(event) => setNoDebt(event.target.checked)}
            className="h-4 w-4 shrink-0 accent-accent lm-focus-ring"
          />
          <span>No debt (zero-debt names only, Financials excluded)</span>
        </label>
      )}
      {noDebt && noDebtSnapshot && (
        <p data-testid="backtest-no-debt-note" className="text-role-caption text-muted">
          Each pick is 1/11 of the portfolio. Sectors with no zero-debt name stay in cash at 0%,
          so the portfolio is often only partly invested.
        </p>
      )}
      <BacktestBody key={noDebt ? "no-debt" : "all"} snapshot={snapshot} />
    </div>
  );
}

function BacktestBody({ snapshot }: { snapshot: BacktestSnapshot }) {
  const years = selectableBacktestYears(snapshot);
  const defaultStart = years[0];
  const defaultEnd = years[years.length - 1];

  const initialResult = computeBacktestWindow(snapshot.yearly, defaultStart, defaultEnd);
  if (!initialResult.ok) {
    throw new Error(initialResult.error);
  }

  const [startYear, setStartYear] = useState<number>(defaultStart);
  const [endYear, setEndYear] = useState<number>(defaultEnd);
  const [activeWindow, setActiveWindow] = useState<BacktestWindowSummary>(initialResult.window);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const applyRange = (nextStart: number, nextEnd: number) => {
    const result = computeBacktestWindow(snapshot.yearly, nextStart, nextEnd);
    if (!result.ok) {
      setErrorMessage(result.error);
      return;
    }
    setStartYear(nextStart);
    setEndYear(nextEnd);
    setActiveWindow(result.window);
    setErrorMessage(null);
  };

  return (
    <div className="space-y-6">
      <Card variant="raised" className="space-y-4">
        <div className="flex flex-wrap items-end gap-4">
          <label className="flex flex-col gap-2 text-role-caption">
            <span className="text-muted">Start year</span>
            <select
              data-testid="backtest-start-year"
              value={startYear}
              onChange={(event) => applyRange(Number(event.target.value), endYear)}
              className="min-h-11 rounded-control-md border border-edge-control bg-surface px-3 py-2 text-role-caption text-strong lm-focus-ring"
            >
              {years.map((year) => (
                <option key={year} value={year}>
                  {year}
                </option>
              ))}
            </select>
          </label>

          <label className="flex flex-col gap-2 text-role-caption">
            <span className="text-muted">End year</span>
            <select
              data-testid="backtest-end-year"
              value={endYear}
              onChange={(event) => applyRange(startYear, Number(event.target.value))}
              className="min-h-11 rounded-control-md border border-edge-control bg-surface px-3 py-2 text-role-caption text-strong lm-focus-ring"
            >
              {years.map((year) => (
                <option key={year} value={year}>
                  {year}
                </option>
              ))}
            </select>
          </label>

          {!activeWindow.isFullWindow && (
            <Button
              type="button"
              variant="secondary"
              size="md"
              data-testid="backtest-reset-window"
              onClick={() => applyRange(defaultStart, defaultEnd)}
            >
              Full period ({defaultStart}–{defaultEnd})
            </Button>
          )}
        </div>

        <p data-testid="backtest-window-dates" className="text-role-caption text-muted font-mono">
          {activeWindow.startDate} to {activeWindow.endDate} ({activeWindow.yearsCount} counted years)
        </p>

        {errorMessage && (
          <p
            role="status"
            data-testid="backtest-window-error"
            className="text-role-caption text-danger"
          >
            {errorMessage}
          </p>
        )}
      </Card>

      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <Card variant="raised" className="space-y-1">
          <div className="flex items-center gap-2 text-role-caption text-muted">
            <span className="inline-block w-3 h-0.5 bg-strong" aria-hidden="true" />
            <span>Picks (sector top OE yield)</span>
          </div>
          <p
            data-testid="backtest-portfolio-end"
            className="text-2xl sm:text-3xl font-bold font-mono tabular-nums text-strong"
          >
            {fmtDollars(activeWindow.portfolio.endValue)}
          </p>
          <p data-testid="backtest-portfolio-cagr" className="text-role-caption text-muted font-mono tabular-nums">
            {fmtPct(activeWindow.portfolio.cagr)} CAGR
          </p>
        </Card>

        <Card variant="raised" className="space-y-1">
          <div className="flex items-center gap-2 text-role-caption text-muted">
            <span className="inline-block w-3 h-0.5 bg-chart-baseline" aria-hidden="true" />
            <span>All-eligible baseline</span>
          </div>
          <p
            data-testid="backtest-baseline-end"
            className="text-2xl sm:text-3xl font-bold font-mono tabular-nums text-strong"
          >
            {fmtDollars(activeWindow.baseline.endValue)}
          </p>
          <p data-testid="backtest-baseline-cagr" className="text-role-caption text-muted font-mono tabular-nums">
            {fmtPct(activeWindow.baseline.cagr)} CAGR
          </p>
        </Card>

        <Card variant="raised" className="space-y-1">
          <div className="flex items-center gap-2 text-role-caption text-muted">
            <span
              className="inline-block w-3 h-0.5 border-t-2 border-dashed border-muted"
              aria-hidden="true"
            />
            <span>SPY</span>
          </div>
          <p
            data-testid="backtest-spy-end"
            className="text-2xl sm:text-3xl font-bold font-mono tabular-nums text-strong"
          >
            {fmtDollars(activeWindow.spy.endValue)}
          </p>
          <p data-testid="backtest-spy-cagr" className="text-role-caption text-muted font-mono tabular-nums">
            {fmtPct(activeWindow.spy.cagr)} CAGR
          </p>
        </Card>
      </div>

      <Card variant="raised" className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2 text-role-caption">
          <span className="font-medium text-strong">Growth of $1</span>
          <div className="flex flex-wrap items-center gap-4 text-role-caption text-muted">
            <span className="inline-flex items-center gap-2">
              <span className="inline-block w-3 h-0.5 bg-strong" aria-hidden="true" />
              Picks
            </span>
            <span className="inline-flex items-center gap-2">
              <span className="inline-block w-3 h-0.5 bg-chart-baseline" aria-hidden="true" />
              Baseline
            </span>
            <span className="inline-flex items-center gap-2">
              <span
                className="inline-block w-3 h-0.5 border-t-2 border-dashed border-muted"
                aria-hidden="true"
              />
              SPY
            </span>
          </div>
        </div>

        <GrowthChart series={activeWindow.series} />

        <div className="flex flex-wrap items-center justify-between gap-2 text-role-caption text-muted">
          <p data-testid="backtest-beat-spy">
            Beat SPY in {activeWindow.beatSpyCount} of {activeWindow.yearsCount} counted years.
          </p>
          {activeWindow.isFullWindow && (
            <p className="font-mono tabular-nums">
              Full-window daily max drawdown: Picks {fmtPct(snapshot.max_drawdown.portfolio)},
              Baseline {fmtPct(snapshot.max_drawdown.baseline)}, SPY{" "}
              {fmtPct(snapshot.max_drawdown.spy)}
            </p>
          )}
        </div>
      </Card>

      <Card variant="muted" className="space-y-2 text-role-caption text-muted">
        <h2 className="text-role-card text-strong">Caveats and baseline</h2>
        <ul data-testid="backtest-caveats" className="list-disc pl-6 space-y-1">
          <li>The stock list is today&apos;s S&amp;P 500.</li>
          <li>
            Names that left the index are missing, which favors both the picks and the baseline.
          </li>
          <li>The baseline is an equal-weight hold of every eligible name in that same list.</li>
          <li>
            If the picks beat SPY but not the baseline, the edge is group picking, not the list
            itself.
          </li>
          {snapshot.excluded_years.map((item) => (
            <li key={item.year}>
              Excluded year {item.year} ({item.start_date} to {item.end_date}): {item.reason}.
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}
