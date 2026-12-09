import type { SectorRow } from "./sectorTable";

export type ScreenSummaryInput = {
  indexLabel: string;
  priceAsOf: string | null;
  rows: Array<Pick<SectorRow, "ticker" | "oe_yield">>;
  excludedCount: number;
};

/**
 * Build the plain-language summary paragraph shown above the /screen table.
 * Reflects the active index toggle and any debt, sector, or SIC filters.
 */
export function buildScreenSummary(input: ScreenSummaryInput): string {
  const datePart = input.priceAsOf ? ` as of ${input.priceAsOf}` : "";
  const count = input.rows.length;
  const ranked = input.rows.filter(
    (r) => r.oe_yield != null && Number.isFinite(r.oe_yield),
  );
  const sorted = [...ranked].sort(
    (a, b) => (b.oe_yield as number) - (a.oe_yield as number),
  );
  const blankCount = count - sorted.length;

  let median: number | null = null;
  if (sorted.length > 0) {
    const mid = Math.floor(sorted.length / 2);
    median =
      sorted.length % 2 === 1
        ? (sorted[mid].oe_yield as number)
        : ((sorted[mid - 1].oe_yield as number) +
            (sorted[mid].oe_yield as number)) /
          2;
  }

  const parts: string[] = [];
  if (median != null) {
    parts.push(
      `${input.indexLabel}${datePart}: ${sorted.length} of ${count} names ranked, median OE yield ${(median * 100).toFixed(1)}%.`,
    );
  } else {
    parts.push(
      `${input.indexLabel}${datePart}: 0 of ${count} names ranked.`,
    );
  }

  if (sorted.length > 0) {
    const top = sorted
      .slice(0, 3)
      .map((r) => `${r.ticker} (${((r.oe_yield as number) * 100).toFixed(1)}%)`)
      .join(", ");
    parts.push(`Top ${Math.min(3, sorted.length)}: ${top}.`);
  }

  const tailParts: string[] = [];
  if (blankCount > 0) {
    tailParts.push(
      `${blankCount} ${blankCount === 1 ? "row has" : "rows have"} a blank OE yield`,
    );
  }
  tailParts.push(
    `${input.excludedCount} ${input.excludedCount === 1 ? "name" : "names"} left out (no 10-K facts or price)`,
  );
  parts.push(`${tailParts.join("; ")}.`);

  return parts.join(" ");
}
