import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { parseAnalysis, type Analysis } from "./analysis.ts";
import { COMPANY_BLURBS } from "./companyBlurbs.ts";
import type { PeerRow } from "./peersCopy.ts";
import {
  buildTickerReport,
  getCompanyBlurb,
  peersSnapshotNote,
} from "./tickerReport.ts";

function peerRow(overrides: Partial<PeerRow> = {}): PeerRow {
  return {
    ticker: "MSFT",
    name: "Microsoft Corp",
    oe_yield: 0.03,
    oe_yield_cons: 0.028,
    oe_yield_basis: "5y avg",
    payback_years: 33.3,
    payback_cons: 35.7,
    payback_basis: "5y avg",
    ni_margin: 0.35,
    debt_to_equity: 0.25,
    no_debt: false,
    debt_state: "positive",
    fy: 2025,
    sector: "Information Technology",
    sub_industry: "Systems Software",
    current: false,
    price: 400,
    ...overrides,
  };
}

function sp1500Analysis(overrides: Partial<Analysis> = {}): Analysis {
  return {
    ticker: "AAPL",
    company_name: "Apple Inc.",
    years: ["2025", "2024", "2023"],
    rows: [
      {
        metric: "Owner Earnings per Share",
        values: { "2025": "$7.00", "2024": "$6.00", "2023": "$5.00" },
        raw: { "2025": 7.0, "2024": 6.0, "2023": 5.0 },
      },
      {
        metric: "30 Year Treasury (DGS30)",
        values: { "2025": "4.50%", "2024": "4.20%", "2023": "4.00%" },
        raw: { "2025": 4.5, "2024": 4.2, "2023": 4.0 },
      },
      {
        metric: "Owner Earnings / 30 Year Treasury per Share",
        values: { "2025": "$155.56", "2024": "$142.86", "2023": "$125.00" },
        raw: { "2025": 155.56, "2024": 142.86, "2023": 125.0 },
      },
      {
        metric: "Shares Outstanding",
        values: { "2025": "15.0B", "2024": "15.2B", "2023": "15.5B" },
        raw: { "2025": 15_000_000_000, "2024": 15_200_000_000, "2023": 15_500_000_000 },
      },
      {
        metric: "Debt per Share",
        values: { "2025": "$6.50", "2024": "$6.80", "2023": "$7.00" },
        raw: { "2025": 6.5, "2024": 6.8, "2023": 7.0 },
      },
    ],
    treasury_dgs30_pct: 4.5,
    treasury_dgs30_as_of: "2026-04-10",
    previous_close: 200.0,
    previous_close_as_of: "2026-04-10",
    payback: {
      price: 200.0,
      oe_per_share_latest: 7.0,
      oe_per_share_5y_avg: 6.0,
      oe_avg_years: 3,
      years_at_latest: 28.57,
      years_at_5y_avg: 33.33,
      years_conservative: 33.33,
      conservative_basis: "3y avg",
      treasury_years: 22.22,
      pays_back: true,
    },
    oe_basis_note: null,
    classification: {
      scheme: "gics",
      sector: "Information Technology",
      industry: "Technology Hardware, Storage & Peripherals",
      sic: 3571,
      sic_description: "Electronic Computers",
      link: "/sector/information-technology",
    },
    peers: {
      basis: "gics",
      group: "Information Technology",
      sub_industry: "Technology Hardware, Storage & Peripherals",
      fallback: false,
      total: 8,
      peers: [],
      rows: [
        peerRow({
          ticker: "AAPL",
          name: "Apple Inc.",
          current: true,
          price: 200,
          oe_yield_cons: 0.03,
          oe_yield_basis: "3y avg",
          payback_cons: 33.33,
          payback_basis: "3y avg",
          debt_to_equity: 1.5,
          oe_note: "Owner earnings excludes R&D capitalization.",
        }),
        peerRow({ ticker: "P1" }),
        peerRow({ ticker: "P2" }),
        peerRow({ ticker: "P3" }),
        peerRow({ ticker: "P4" }),
        peerRow({ ticker: "P5" }),
        peerRow({ ticker: "P6" }),
      ],
    },
    ...overrides,
  };
}

describe("buildTickerReport", () => {
  it("builds all six sections for a full S&P 1500 GICS payload", () => {
    const report = buildTickerReport(sp1500Analysis(), {
      blurb: "  Designs consumer devices and services.  ",
      fiscalYearEndPrices: { "2023": 100, "2024": 142.86, "2025": 200 },
    });

    assert.equal(report.price.ticker, "AAPL");
    assert.equal(report.price.companyName, "Apple Inc.");
    assert.equal(report.price.price, 200);
    assert.equal(report.price.priceAsOf, "2026-04-10");

    assert.equal(report.business.classification?.scheme, "gics");
    assert.equal(report.business.classification?.schemeLabel, "GICS");
    assert.equal(report.business.sectorSlug, "information-technology");
    assert.equal(report.business.blurb, "Designs consumer devices and services.");

    assert.equal(report.dollar.treasuryPct, 4.5);
    assert.equal(report.dollar.treasuryAsOf, "2026-04-10");
    assert.equal(report.dollar.treasuryCentsPerDollar, 4.5);
    assert.equal(report.dollar.latestFiscalYear, "2025");
    assert.ok(Math.abs((report.dollar.latestYield ?? 0) - 0.035) < 1e-9);
    assert.ok(Math.abs((report.dollar.avgYield ?? 0) - 0.03) < 1e-9);
    assert.ok(Math.abs((report.dollar.conservativeYield ?? 0) - 0.03) < 1e-9);
    assert.equal(report.dollar.conservativeBasis, "3y avg");
    assert.equal(report.dollar.conservativeOePerShare, 6.0);
    assert.ok(Math.abs((report.dollar.conservativeCentsPerDollar ?? 0) - 3.0) < 1e-9);
    assert.ok(Math.abs((report.dollar.spreadCentsPerDollar ?? 0) - -1.5) < 1e-9);
    assert.equal(report.dollar.paysBack, true);
    assert.ok(report.dollar.paybackSummary?.includes("AAPL") || report.dollar.paybackSummary?.includes("33.3 years"));

    assert.equal(report.peers.basis, "gics");
    assert.equal(report.peers.rows.length, 6);
    assert.equal(report.peers.rows[0].ticker, "AAPL");
    assert.equal(report.peers.rows[0].current, true);
    assert.deepEqual(
      report.peers.rows.slice(1).map((r) => r.ticker),
      ["P1", "P2", "P3", "P4", "P5"],
    );

    assert.equal(report.history.firstYear, "2023");
    assert.equal(report.history.lastYear, "2025");
    assert.deepEqual(
      report.history.rows.map((r) => r.year),
      ["2023", "2024", "2025"],
    );
    assert.equal(report.history.rows[0].fiscalYearEndPrice, 100);
    assert.ok(Math.abs((report.history.rows[0].pctDiff ?? 0) - -0.2) < 1e-9);
    assert.equal(report.history.rows[1].fiscalYearEndPrice, 142.86);
    assert.equal(report.history.rows[1].pctDiff, 0);
    assert.equal(report.history.rows[2].fiscalYearEndPrice, 200);
    assert.ok((report.history.rows[2].pctDiff ?? 0) > 0);

    assert.deepEqual(report.value.oeTrend, {
      trend: "rising",
      firstYear: "2023",
      lastYear: "2025",
    });
    assert.equal(report.value.sharesOutstandingLatest, 15_000_000_000);
    assert.equal(report.value.sharesOutstandingFirst, 15_500_000_000);
    assert.equal(report.value.debtPerShareLatest, 6.5);
    assert.equal(report.value.oeNote, "Owner earnings excludes R&D capitalization.");
    assert.equal(report.value.url, "https://longmuch.com/AAPL");
  });

  it("omits sectorSlug for non-S&P ICB and SIC classifications", () => {
    const icb = buildTickerReport(
      sp1500Analysis({
        classification: {
          scheme: "icb",
          sector: "Technology",
          industry: "Software",
          link: null,
        },
      }),
    );
    assert.equal(icb.business.classification?.schemeLabel, "ICB");
    assert.equal(icb.business.sectorSlug, null);

    const sic = buildTickerReport(
      sp1500Analysis({
        classification: {
          scheme: "sic",
          sector: "Manufacturing",
          industry: "Electronic Computers",
          sic: 3571,
          sic_description: "Electronic Computers",
          link: null,
        },
      }),
    );
    assert.equal(sic.business.classification?.schemeLabel, "SEC SIC");
    assert.equal(sic.business.classification?.sicDescription, "Electronic Computers");
    assert.equal(sic.business.sectorSlug, null);
  });

  it("handles missing DGS30 without producing NaN", () => {
    const report = buildTickerReport(
      sp1500Analysis({
        treasury_dgs30_pct: null,
        treasury_dgs30_as_of: null,
        payback: {
          price: 200,
          oe_per_share_latest: 7.0,
          oe_per_share_5y_avg: 6.0,
          oe_avg_years: 3,
          years_at_latest: 28.57,
          years_at_5y_avg: 33.33,
          years_conservative: 33.33,
          conservative_basis: "3y avg",
          treasury_years: null,
          pays_back: true,
        },
      }),
    );
    assert.equal(report.dollar.treasuryPct, null);
    assert.equal(report.dollar.treasuryAsOf, null);
    assert.equal(report.dollar.treasuryYears, null);
    assert.equal(report.dollar.treasuryCentsPerDollar, null);
    assert.equal(report.dollar.spreadCentsPerDollar, null);
  });

  it("handles missing oe_note, missing blurb, and missing fiscalYearEndPrices", () => {
    const report = buildTickerReport(
      sp1500Analysis({
        ticker: "XYZ",
        oe_basis_note: "net income (financial)",
        peers: {
          basis: "gics",
          group: "Financials",
          sub_industry: "Diversified Banks",
          fallback: false,
          total: 1,
          peers: [],
          rows: [peerRow({ ticker: "XYZ", current: true, oe_note: null })],
        },
      }),
    );
    assert.equal(report.business.blurb, null);
    assert.equal(report.value.oeNote, null);
    assert.equal(report.value.oeBasisNote, "net income (financial)");
    for (const row of report.history.rows) {
      assert.equal(row.fiscalYearEndPrice, null);
      assert.equal(row.pctDiff, null);
    }
  });

  it("uses the curated blurb by default for a curated ticker", () => {
    const report = buildTickerReport(sp1500Analysis({ ticker: "aapl" }));
    assert.equal(report.business.blurb, COMPANY_BLURBS.AAPL);
    assert.equal(getCompanyBlurb("aapl"), COMPANY_BLURBS.AAPL);
  });

  it("returns null for an uncurated ticker", () => {
    const report = buildTickerReport(sp1500Analysis({ ticker: "INTC" }));
    assert.equal(report.business.blurb, null);
    assert.equal(getCompanyBlurb("INTC"), null);
    assert.equal(getCompanyBlurb("toString"), null);
  });

  it("lets an explicit options.blurb override the curated blurb", () => {
    const report = buildTickerReport(sp1500Analysis({ ticker: "AAPL" }), {
      blurb: "  Custom override blurb.  ",
    });
    assert.equal(report.business.blurb, "Custom override blurb.");
  });

  it("parses only finite positive fiscal_year_end_prices in parseAnalysis", () => {
    const parsed = parseAnalysis({
      ticker: "AAPL",
      years: ["2024", "2025"],
      rows: [],
      fiscal_year_end_prices: {
        "2024": 250.42,
        "2025": 0,
        "2023": -5,
        "2022": Number.NaN,
        "2021": Number.POSITIVE_INFINITY,
        "2020": "bad",
      },
    });
    assert.deepEqual(parsed?.fiscal_year_end_prices, { "2024": 250.42 });

    const missing = parseAnalysis({
      ticker: "AAPL",
      years: ["2024"],
      rows: [],
    });
    assert.equal(missing?.fiscal_year_end_prices, undefined);

    const empty = parseAnalysis({
      ticker: "AAPL",
      years: ["2024"],
      rows: [],
      fiscal_year_end_prices: { "2024": -1 },
    });
    assert.equal(empty?.fiscal_year_end_prices, null);
  });

  it("computes pctDiff sign and value from (price - implied) / implied", () => {
    const report = buildTickerReport(
      sp1500Analysis({
        years: ["2025", "2024", "2023"],
        rows: [
          {
            metric: "Owner Earnings / 30 Year Treasury per Share",
            values: { "2025": "$100.00", "2024": "$200.00", "2023": "$0.00" },
            raw: { "2025": 100, "2024": 200, "2023": 0 },
          },
        ],
      }),
      {
        fiscalYearEndPrices: { "2025": 125, "2024": 150, "2023": 50 },
      },
    );
    const byYear = new Map(report.history.rows.map((r) => [r.year, r]));
    assert.equal(byYear.get("2025")?.pctDiff, 0.25);
    assert.equal(byYear.get("2024")?.pctDiff, -0.25);
    assert.equal(byYear.get("2023")?.pctDiff, null);

    const allNull = buildTickerReport(sp1500Analysis(), {
      fiscalYearEndPrices: { "2025": null, "2024": null, "2023": null },
    });
    assert.equal(
      allNull.history.rows.some((r) => r.fiscalYearEndPrice !== null),
      false,
    );
  });

  it("overlays live price, yield, basis, and payback onto the current peer row", () => {
    const report = buildTickerReport(
      sp1500Analysis({
        previous_close: 339.98,
        previous_close_as_of: "2026-12-31",
        payback: {
          price: 339.98,
          oe_per_share_latest: 8.5,
          oe_per_share_5y_avg: 7.218,
          oe_avg_years: 5,
          years_at_latest: 40.0,
          years_at_5y_avg: 47.1,
          years_conservative: 47.1,
          conservative_basis: "5y avg",
          treasury_years: 21.3,
          pays_back: true,
        },
        peers: {
          basis: "gics",
          group: "Information Technology",
          sub_industry: "Technology Hardware, Storage & Peripherals",
          fallback: false,
          total: 8,
          peers: [],
          rows: [
            peerRow({
              ticker: "AAPL",
              name: "Apple Inc.",
              current: true,
              price: 343.4,
              price_as_of: "2026-12-30",
              oe_yield_cons: 0.021,
              oe_yield_basis: "latest",
              payback_cons: 47.6,
              payback_basis: "latest",
            }),
            peerRow({
              ticker: "P1",
              price: 120.0,
              price_as_of: "2026-12-30",
              oe_yield_cons: 0.05,
              payback_cons: 20.0,
            }),
          ],
        },
      }),
    );

    const currentRow = report.peers.rows[0];
    assert.equal(currentRow.ticker, "AAPL");
    assert.equal(currentRow.current, true);
    assert.equal(currentRow.price, report.price.price);
    assert.equal(currentRow.price, 339.98);
    assert.equal(currentRow.oeYieldCons, report.dollar.conservativeYield);
    assert.equal(currentRow.oeYieldBasis, "5y avg");
    assert.equal(currentRow.paybackCons, 47.1);
    assert.equal(currentRow.paybackBasis, "5y avg");

    assert.equal(report.peers.rows[1].price, 120.0);
    assert.equal(report.peers.rows[1].paybackCons, 20.0);
    assert.equal(report.peers.peersAsOf, "2026-12-30");
    assert.equal(
      peersSnapshotNote(report),
      "AAPL uses the 2026-12-31 close. Peer rows use the 2026-12-30 snapshot.",
    );
  });

  it("handles null live price and non-paying-back live values cleanly", () => {
    const noLivePrice = buildTickerReport(
      sp1500Analysis({
        previous_close: null,
        previous_close_as_of: null,
        payback: null,
        peers: {
          basis: "gics",
          group: "Information Technology",
          sub_industry: "Technology Hardware, Storage & Peripherals",
          fallback: false,
          total: 2,
          peers: [],
          rows: [
            peerRow({
              ticker: "AAPL",
              name: "Apple Inc.",
              current: true,
              price: 343.4,
              price_as_of: "2026-12-30",
              oe_yield_cons: 0.021,
              oe_yield_basis: "5y avg",
              payback_cons: 47.6,
              payback_basis: "5y avg",
            }),
          ],
        },
      }),
    );

    assert.equal(noLivePrice.price.price, null);
    assert.equal(noLivePrice.peers.rows[0].price, 343.4);
    assert.equal(noLivePrice.peers.rows[0].oeYieldCons, 0.021);
    assert.equal(noLivePrice.peers.rows[0].paybackCons, 47.6);
    assert.equal(noLivePrice.peers.peersAsOf, "2026-12-30");
    assert.equal(
      peersSnapshotNote(noLivePrice),
      "Snapshot values as of 2026-12-30.",
    );

    const negativeLiveOe = buildTickerReport(
      sp1500Analysis({
        previous_close: 200,
        previous_close_as_of: "2026-12-31",
        payback: {
          price: 200,
          oe_per_share_latest: -2.0,
          oe_per_share_5y_avg: null,
          oe_avg_years: null,
          years_at_latest: null,
          years_at_5y_avg: null,
          years_conservative: null,
          conservative_basis: null,
          treasury_years: 22.22,
          pays_back: false,
        },
        peers: {
          basis: "gics",
          group: "Information Technology",
          sub_industry: "Technology Hardware, Storage & Peripherals",
          fallback: false,
          total: 2,
          peers: [],
          rows: [
            peerRow({
              ticker: "AAPL",
              current: true,
              price: 205,
              price_as_of: "2026-12-30",
              oe_yield_cons: 0.03,
              oe_yield_basis: "latest",
              payback_cons: 33.3,
              payback_basis: "latest",
            }),
          ],
        },
      }),
    );

    assert.equal(negativeLiveOe.peers.rows[0].price, 200);
    assert.equal(
      negativeLiveOe.peers.rows[0].oeYieldCons,
      negativeLiveOe.dollar.conservativeYield,
    );
    assert.equal(negativeLiveOe.peers.rows[0].oeYieldBasis, "latest");
    assert.equal(negativeLiveOe.peers.rows[0].paybackCons, null);
    assert.equal(negativeLiveOe.peers.rows[0].paybackBasis, null);

    const livePriceNoPayback = buildTickerReport(
      sp1500Analysis({
        previous_close: 200,
        previous_close_as_of: "2026-12-31",
        payback: null,
        peers: {
          basis: "gics",
          group: "Information Technology",
          sub_industry: "Technology Hardware, Storage & Peripherals",
          fallback: false,
          total: 2,
          peers: [],
          rows: [
            peerRow({
              ticker: "AAPL",
              current: true,
              price: 205,
              price_as_of: "2026-12-30",
              oe_yield_cons: 0.03,
              oe_yield_basis: "latest",
              payback_cons: 33.3,
              payback_basis: "latest",
            }),
          ],
        },
      }),
    );

    assert.equal(livePriceNoPayback.peers.rows[0].price, 200);
    assert.equal(livePriceNoPayback.peers.rows[0].oeYieldCons, null);
    assert.equal(livePriceNoPayback.peers.rows[0].oeYieldBasis, null);
    assert.equal(livePriceNoPayback.peers.rows[0].paybackCons, null);
    assert.equal(livePriceNoPayback.peers.rows[0].paybackBasis, null);
  });

  it("omits peersSnapshotNote when dates match or peer rows have no snapshot date", () => {
    const sameDate = buildTickerReport(
      sp1500Analysis({
        previous_close: 200,
        previous_close_as_of: "2026-12-30",
        peers: {
          basis: "gics",
          group: "Information Technology",
          sub_industry: "Technology Hardware, Storage & Peripherals",
          fallback: false,
          total: 2,
          peers: [],
          rows: [
            peerRow({ ticker: "AAPL", current: true, price_as_of: "2026-12-30" }),
            peerRow({ ticker: "P1", price_as_of: "2026-12-30" }),
          ],
        },
      }),
    );
    assert.equal(peersSnapshotNote(sameDate), null);

    const noDate = buildTickerReport(sp1500Analysis());
    assert.equal(noDate.peers.peersAsOf, null);
    assert.equal(peersSnapshotNote(noDate), null);
  });
});
