import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { buildScreenSummary } from "./screenSummary.ts";
import type { SectorRow } from "./sectorTable.ts";

function row(
  ticker: string,
  oeYield: number | null,
  overrides: Partial<SectorRow> = {},
): SectorRow {
  return {
    ticker,
    name: `${ticker} Inc`,
    oe_yield: oeYield,
    payback_years: oeYield && oeYield > 0 ? 1 / oeYield : null,
    ni_margin: 0.15,
    years: 5,
    debt_to_equity: 0.5,
    no_debt: false,
    debt_state: "positive",
    fy: 2025,
    sector: "Information Technology",
    sub_industry: "Software",
    ...overrides,
  };
}

describe("buildScreenSummary", () => {
  it("states index, date, ranked of count, median OE yield, top 3, blank count, and excluded count", () => {
    const summary = buildScreenSummary({
      indexLabel: "S&P 500",
      priceAsOf: "2026-11-30",
      rows: [
        row("CHTR", 0.3088),
        row("LYB", 0.1904),
        row("AES", 0.1665),
        row("MSFT", 0.04),
        row("AAPL", 0.03),
        row("ADT", null),
      ],
      excludedCount: 2,
    });
    assert.equal(
      summary,
      "S&P 500 as of 2026-11-30: 5 of 6 names ranked, median OE yield 16.7%. Top 3: CHTR (30.9%), LYB (19.0%), AES (16.7%). 1 row has a blank OE yield; 2 names left out (no 10-K facts or price).",
    );
  });

  it("handles even count median, omits zero blank-row count, and handles fewer than 3 ranked rows after filtering", () => {
    const summary = buildScreenSummary({
      indexLabel: "S&P 1500",
      priceAsOf: "2026-11-30",
      rows: [row("NVDA", 0.05), row("GOOG", 0.03)],
      excludedCount: 1,
    });
    assert.equal(
      summary,
      "S&P 1500 as of 2026-11-30: 2 of 2 names ranked, median OE yield 4.0%. Top 2: NVDA (5.0%), GOOG (3.0%). 1 name left out (no 10-K facts or price).",
    );
  });

  it("handles zero ranked rows cleanly", () => {
    const summary = buildScreenSummary({
      indexLabel: "S&P 400",
      priceAsOf: "2026-11-30",
      rows: [row("ARR", null)],
      excludedCount: 0,
    });
    assert.equal(
      summary,
      "S&P 400 as of 2026-11-30: 0 of 1 names ranked. 1 row has a blank OE yield; 0 names left out (no 10-K facts or price).",
    );
  });
});
