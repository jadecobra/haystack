import type { PaybackBlock } from "./paybackCopy";
import type { PeersBlock } from "./peersCopy";

export type TickerMetricRow = {
  metric: string;
  values: Record<string, string>;
  raw?: Record<string, number | null>;
};

export type TickerSummaryInput = {
  ticker: string;
  years: string[];
  rows: TickerMetricRow[];
  message?: string | null;
  previous_close?: number | null;
  payback?: PaybackBlock | null;
  peers?: PeersBlock | null;
  /** Preformatted payback sentence from paybackSentence(), merged into the summary. */
  paybackLine?: string | null;
};

export type OeTrend = "rising" | "falling" | "mixed";

export type OeTrendResult = {
  trend: OeTrend;
  firstYear: string;
  lastYear: string;
};

/**
 * Conservative owner-earnings yield: the lower of latest and N-year average
 * owner earnings per share divided by price. Ties take the average label.
 */
export function conservativeOeYield(
  payback: PaybackBlock | null | undefined,
): { yield: number; label: string } | null {
  if (!payback || !(payback.price > 0)) return null;
  const latest =
    payback.oe_per_share_latest != null
      ? payback.oe_per_share_latest / payback.price
      : null;
  const avg =
    payback.oe_per_share_5y_avg != null
      ? payback.oe_per_share_5y_avg / payback.price
      : null;
  const avgLabel =
    payback.oe_avg_years != null && payback.oe_avg_years > 0
      ? `${payback.oe_avg_years}y avg`
      : "5y avg";
  if (latest === null && avg === null) return null;
  if (avg === null) return { yield: latest as number, label: "latest" };
  if (latest === null) return { yield: avg, label: avgLabel };
  if (latest < avg) return { yield: latest, label: "latest" };
  return { yield: avg, label: avgLabel };
}

function lastFiveFiscalYears(years: string[]): string[] {
  return [...years].sort((a, b) => Number(a) - Number(b)).slice(-5);
}

/**
 * Fixed rule for the multi-year Owner Earnings per Share trend over the last 5 fiscal years only:
 * 1. Sort shown years chronologically (oldest to newest), take the last 5 fiscal years, and keep finite raw values.
 * 2. Require at least two non-null years; otherwise return null.
 * 3. Compare each consecutive pair of years:
 *    - "rising": every year-over-year change is >= 0 and at least one is > 0.
 *    - "falling": every year-over-year change is <= 0 and at least one is < 0.
 *    - "mixed": both positive and negative changes occur, or all years are flat.
 */
export function oeTrend(
  years: string[],
  rows: TickerMetricRow[],
): OeTrendResult | null {
  const oeRow = rows.find((r) => r.metric === "Owner Earnings per Share");
  if (!oeRow?.raw) return null;

  const recentYears = lastFiveFiscalYears(years);
  const points: Array<{ year: string; value: number }> = [];
  for (const year of recentYears) {
    const val = oeRow.raw[year];
    if (typeof val === "number" && Number.isFinite(val)) {
      points.push({ year, value: val });
    }
  }
  if (points.length < 2) return null;

  let hasUp = false;
  let hasDown = false;
  for (let i = 1; i < points.length; i += 1) {
    const diff = points[i].value - points[i - 1].value;
    if (diff > 0) hasUp = true;
    else if (diff < 0) hasDown = true;
  }

  let trend: OeTrend = "mixed";
  if (hasUp && !hasDown) trend = "rising";
  else if (hasDown && !hasUp) trend = "falling";

  return {
    trend,
    firstYear: points[0].year,
    lastYear: points[points.length - 1].year,
  };
}

/**
 * Summarize data gaps from the analyze message (SEC XBRL field gaps and
 * missing Treasury years) over the last 5 fiscal years only, plus missing prior close.
 * Returns null when there are no gaps.
 */
export function tickerDataGaps(input: TickerSummaryInput): string | null {
  const clauses: string[] = [];
  const msg = input.message ?? "";
  const recentYears = new Set(lastFiveFiscalYears(input.years));

  const gapsMatch = msg.match(/;\s*gaps:\s*([^;]+(?:;\s*\d{4}:[^;]+)*)/i);
  if (gapsMatch) {
    const entries = gapsMatch[1]
      .split(";")
      .map((s) => s.trim())
      .filter(Boolean);
    for (const entry of entries) {
      const colonIdx = entry.indexOf(":");
      if (colonIdx > 0) {
        const year = entry.slice(0, colonIdx).trim();
        if (recentYears.size > 0 && !recentYears.has(year)) continue;
        const fields = entry
          .slice(colonIdx + 1)
          .split(",")
          .map((f) => f.trim())
          .filter(Boolean)
          .join(", ");
        if (year && fields) {
          clauses.push(`${year} missing ${fields}`);
        }
      }
    }
  }

  const treasuryMatch = msg.match(/;\s*treasury missing:\s*([^;]+)/i);
  if (treasuryMatch) {
    const yrs = treasuryMatch[1]
      .split(",")
      .map((y) => y.trim())
      .filter((y) => Boolean(y) && (recentYears.size === 0 || recentYears.has(y)))
      .join(", ");
    if (yrs) {
      clauses.push(`${yrs} missing 30-year Treasury yield`);
    }
  }

  if (input.previous_close == null && input.payback == null) {
    clauses.push("price-based metrics are blank (prior close unavailable)");
  }

  if (clauses.length === 0) return null;
  return `Data gaps: ${clauses.join("; ")}.`;
}

function stripRepeatedPrice(paybackLine: string): string {
  const trimmed = paybackLine.replace(/^At \$[\d,]+\.\d{2},?\s+/, "");
  return trimmed.charAt(0).toUpperCase() + trimmed.slice(1);
}

/**
 * Build the plain-language ticker summary shown above the metrics table.
 * Merges the payback sentence into the summary so payback is shown once.
 * When owner earnings cannot be computed, shows the oe_note reason in place of
 * sentences 1 and 2.
 */
export function buildTickerSummary(input: TickerSummaryInput): string | null {
  const oeNote =
    input.peers?.rows?.find((r) => r.current)?.oe_note?.trim() || null;

  const hasOeInPayback =
    input.payback != null &&
    (input.payback.oe_per_share_latest != null ||
      input.payback.oe_per_share_5y_avg != null);
  const oeRow = input.rows.find((r) => r.metric === "Owner Earnings per Share");
  const hasOeInRows =
    oeRow != null &&
    input.years.some(
      (y) =>
        typeof oeRow.raw?.[y] === "number" && Number.isFinite(oeRow.raw[y]),
    );
  const canComputeOe = hasOeInPayback || hasOeInRows;

  const gaps = tickerDataGaps(input);

  if (!canComputeOe) {
    const reason = oeNote
      ? `${input.ticker}: ${oeNote.replace(/\.$/, "")}.`
      : `${input.ticker}: owner earnings could not be computed from available 10-K facts.`;
    return gaps ? `${reason} ${gaps}` : reason;
  }

  const parts: string[] = [];
  const cons = conservativeOeYield(input.payback);
  if (cons && input.payback) {
    parts.push(
      `${input.ticker} earns ${(cons.yield * 100).toFixed(1)}% of its price in owner earnings (${cons.label}) at the last close of $${input.payback.price.toFixed(2)}.`,
    );
  }
  if (input.paybackLine) {
    parts.push(
      cons && input.payback
        ? stripRepeatedPrice(input.paybackLine)
        : input.paybackLine,
    );
  }

  const trend = oeTrend(input.years, input.rows);
  if (trend) {
    parts.push(
      `Owner earnings per share is ${trend.trend} from ${trend.firstYear} to ${trend.lastYear}.`,
    );
  }

  if (gaps) {
    parts.push(gaps);
  }

  return parts.length > 0 ? parts.join(" ") : null;
}
