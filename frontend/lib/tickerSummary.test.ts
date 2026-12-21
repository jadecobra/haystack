import assert from "node:assert/strict";
import { describe, it } from "node:test";
import fc from "fast-check";
import { paybackSentence } from "./paybackCopy.ts";
import {
  buildTickerSummary,
  conservativeOeYield,
  oeTrend,
  tickerDataGaps,
  type TickerSummaryInput,
} from "./tickerSummary.ts";

function baseInput(overrides: Partial<TickerSummaryInput> = {}): TickerSummaryInput {
  return {
    ticker: "AAPL",
    years: ["2025", "2024", "2023", "2022", "2021"],
    rows: [
      {
        metric: "Owner Earnings per Share",
        values: {
          "2025": "$7.00",
          "2024": "$6.50",
          "2023": "$6.00",
          "2022": "$5.50",
          "2021": "$5.00",
        },
        raw: {
          "2025": 7.0,
          "2024": 6.5,
          "2023": 6.0,
          "2022": 5.5,
          "2021": 5.0,
        },
      },
    ],
    message: "32 locked metrics, 5 years (edgar CIK 0000320193)",
    previous_close: 200.0,
    payback: {
      price: 200.0,
      oe_per_share_latest: 7.0,
      oe_per_share_5y_avg: 6.0,
      oe_avg_years: 5,
      years_at_latest: 28.57,
      years_at_5y_avg: 33.33,
      years_conservative: 33.33,
      conservative_basis: "5y avg",
      treasury_years: 21.0,
      pays_back: true,
    },
    peers: null,
    ...overrides,
  };
}

describe("conservativeOeYield", () => {
  it("picks the lower yield and uses Ny avg on ties or lower average", () => {
    assert.deepEqual(
      conservativeOeYield({
        price: 200,
        oe_per_share_latest: 7.0,
        oe_per_share_5y_avg: 6.0,
        oe_avg_years: 5,
        pays_back: true,
      }),
      { yield: 0.03, label: "5y avg" },
    );
    assert.deepEqual(
      conservativeOeYield({
        price: 100,
        oe_per_share_latest: 4.0,
        oe_per_share_5y_avg: 6.0,
        oe_avg_years: 3,
        pays_back: true,
      }),
      { yield: 0.04, label: "latest" },
    );
  });

  it("always returns min(latest, avg) yield and selects average label on ties", () => {
    const numArb = fc.double({ min: -1000, max: 1000, noNaN: true, noDefaultInfinity: true });
    fc.assert(
      fc.property(
        fc.double({ min: 0.01, max: 10000, noNaN: true, noDefaultInfinity: true }),
        numArb,
        numArb,
        fc.integer({ min: 1, max: 10 }),
        (price, latestOe, avgOe, avgYears) => {
          const result = conservativeOeYield({
            price,
            oe_per_share_latest: latestOe,
            oe_per_share_5y_avg: avgOe,
            oe_avg_years: avgYears,
            pays_back: true,
          });
          assert.ok(result !== null);
          const latestY = latestOe / price;
          const avgY = avgOe / price;
          assert.equal(result.yield + 0, Math.min(latestY, avgY) + 0);
          assert.equal(result.label, latestY < avgY ? "latest" : `${avgYears}y avg`);
        },
      ),
      { examples: [[0.01, -0, 0, 1]] },
    );
  });
});

describe("oeTrend", () => {
  it("returns rising for all-positive year-over-year changes", () => {
    assert.deepEqual(oeTrend(baseInput().years, baseInput().rows), {
      trend: "rising",
      firstYear: "2021",
      lastYear: "2025",
    });
  });

  it("computes the trend over the last 5 fiscal years only", () => {
    const res = oeTrend(
      ["2025", "2024", "2023", "2022", "2021", "2020", "2019"],
      [
        {
          metric: "Owner Earnings per Share",
          values: {
            "2025": "$7.00",
            "2024": "$6.50",
            "2023": "$6.00",
            "2022": "$5.50",
            "2021": "$5.00",
            "2020": "$8.00",
            "2019": "$9.00",
          },
          raw: {
            "2025": 7.0,
            "2024": 6.5,
            "2023": 6.0,
            "2022": 5.5,
            "2021": 5.0,
            "2020": 8.0,
            "2019": 9.0,
          },
        },
      ],
    );
    assert.deepEqual(res, {
      trend: "rising",
      firstYear: "2021",
      lastYear: "2025",
    });
  });

  it("classifies the last 5 fiscal years as rising, falling, or mixed from step signs", () => {
    const rawArb = fc.array(
      fc.double({ min: -1000, max: 1000, noNaN: true, noDefaultInfinity: true }),
      { minLength: 2, maxLength: 8 },
    );
    fc.assert(
      fc.property(rawArb, (vals) => {
        const years = vals.map((_, i) => String(2018 + i));
        const raw: Record<string, number> = {};
        const values: Record<string, string> = {};
        years.forEach((y, i) => {
          raw[y] = vals[i];
          values[y] = String(vals[i]);
        });
        const res = oeTrend(years, [
          { metric: "Owner Earnings per Share", values, raw },
        ]);
        assert.ok(res !== null);
        const recent = vals.slice(-5);
        const diffs = recent.slice(1).map((v, i) => v - recent[i]);
        const hasUp = diffs.some((d) => d > 0);
        const hasDown = diffs.some((d) => d < 0);
        const expected =
          hasUp && !hasDown ? "rising" : hasDown && !hasUp ? "falling" : "mixed";
        assert.equal(res.trend, expected);
        assert.equal(res.firstYear, years.slice(-5)[0]);
        assert.equal(res.lastYear, years[years.length - 1]);
      }),
    );
  });

  it("returns falling for all-negative year-over-year changes", () => {
    const res = oeTrend(["2025", "2024", "2023"], [
      {
        metric: "Owner Earnings per Share",
        values: { "2025": "$3.00", "2024": "$4.00", "2023": "$5.00" },
        raw: { "2025": 3.0, "2024": 4.0, "2023": 5.0 },
      },
    ]);
    assert.deepEqual(res, {
      trend: "falling",
      firstYear: "2023",
      lastYear: "2025",
    });
  });

  it("returns mixed when years move in both directions", () => {
    const res = oeTrend(["2025", "2024", "2023"], [
      {
        metric: "Owner Earnings per Share",
        values: { "2025": "$5.00", "2024": "$3.00", "2023": "$4.00" },
        raw: { "2025": 5.0, "2024": 3.0, "2023": 4.0 },
      },
    ]);
    assert.deepEqual(res, {
      trend: "mixed",
      firstYear: "2023",
      lastYear: "2025",
    });
  });
});

describe("tickerDataGaps", () => {
  it("returns null when there are no gaps", () => {
    assert.equal(tickerDataGaps(baseInput()), null);
  });

  it("names each year/metric gap and treasury missing years from a real backend message for the last 5 fiscal years only", () => {
    const gaps = tickerDataGaps(
      baseInput({
        years: ["2026", "2025", "2024", "2023", "2022", "2021", "2010", "2009"],
        message:
          "32 locked metrics, 8 years (edgar CIK 0000320193); gaps: 2010: capex,da; 2021: ocf; 2024: da,capex; treasury missing: 2009,2021,2026",
      }),
    );
    assert.equal(
      gaps,
      "Data gaps: 2024 missing da, capex; 2026 missing 30-year Treasury yield.",
    );
  });
});

describe("buildTickerSummary", () => {
  it("builds yield, merged payback without repeating price, rising trend, and omits gaps when none exist", () => {
    const input = baseInput();
    input.paybackLine = paybackSentence(input.ticker, input.payback);
    const summary = buildTickerSummary(input);
    assert.equal(
      summary,
      "AAPL earns 3.0% of its price in owner earnings (5y avg) at the last close of $200.00. You get your money back in about 33.3 years (5y avg) (about 28.6 years from latest owner earnings), vs ~21.0 years at the 30-year Treasury. Owner earnings per share is rising from 2021 to 2025.",
    );
  });

  it("strips repeated price from negative payback sentence when merged", () => {
    const input = baseInput({
      ticker: "XYZ",
      payback: {
        price: 50.0,
        oe_per_share_latest: -1.0,
        oe_per_share_5y_avg: 0.5,
        oe_avg_years: 5,
        pays_back: false,
      },
    });
    input.paybackLine = paybackSentence(input.ticker, input.payback);
    const summary = buildTickerSummary(input);
    assert.equal(
      summary,
      "XYZ earns -2.0% of its price in owner earnings (latest) at the last close of $50.00. XYZ doesn't pay back on current earnings. Owner earnings per share is rising from 2021 to 2025.",
    );
  });

  it("replaces sentences 1 and 2 with oe_note when owner earnings cannot be computed", () => {
    const summary = buildTickerSummary(
      baseInput({
        ticker: "ARR",
        rows: [
          {
            metric: "Owner Earnings per Share",
            values: { "2025": "—", "2024": "—" },
            raw: { "2025": null, "2024": null },
          },
        ],
        payback: {
          price: 10.0,
          oe_per_share_latest: null,
          oe_per_share_5y_avg: null,
          pays_back: true,
        },
        peers: {
          basis: "sic",
          group: "6798",
          sub_industry: "REIT",
          fallback: false,
          total: 1,
          peers: [],
          rows: [
            {
              ticker: "ARR",
              name: "ARMOUR Residential REIT",
              oe_yield: null,
              payback_years: null,
              ni_margin: null,
              years: 2,
              debt_to_equity: null,
              no_debt: null,
              debt_state: "n/a",
              fy: 2025,
              sector: "Financials",
              sub_industry: "Mortgage REITs",
              current: true,
              oe_note:
                "no owner earnings: no operating cash flow with capex or D&A in the latest 10-K year",
            },
          ],
        },
      }),
    );
    assert.equal(
      summary,
      "ARR: no owner earnings: no operating cash flow with capex or D&A in the latest 10-K year.",
    );
  });
});
