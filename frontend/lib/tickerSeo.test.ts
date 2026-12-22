import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { normalizeTickerSegment } from "../app/utils/ticker.ts";
import {
  screenTickers,
  sitemapPaths,
  tickerPath,
  tickerSeoSentence,
  tickerSeoSummary,
} from "./tickerSeo.ts";

const rows = [
  {
    ticker: "AAPL",
    name: "Apple Inc.",
    sector: "Information Technology",
    index: "sp500",
    oe_yield: 0.0211,
    payback_years: 47.3,
    ni_margin: 0.259,
    price: 341.43,
    fy: 2026,
    price_as_of: "2026-12-11",
  },
  { ticker: "brk.b", name: "Berkshire", oe_yield: null },
  { ticker: "NONAME" },
];

describe("tickerSeoSummary", () => {
  it("builds the headline numbers for a known ticker", () => {
    const s = tickerSeoSummary(rows, "aapl");
    assert.ok(s);
    assert.equal(s.name, "Apple Inc.");
    assert.equal(s.sector, "Information Technology");
    assert.equal(s.indexLabel, "S&P 500");
    assert.equal(s.oeYieldPct, "2.1%");
    assert.equal(s.paybackYears, "47.3");
    const sentence = tickerSeoSentence(s);
    assert.match(sentence, /Apple Inc\. shows a conservative owner-earnings yield of 2\.1%/);
    assert.match(sentence, /as of 2026-12-11/);
  });

  it("returns null for unknown, nameless, or malformed input", () => {
    assert.equal(tickerSeoSummary(rows, "ZZZZ"), null);
    assert.equal(tickerSeoSummary(rows, "NONAME"), null);
    assert.equal(tickerSeoSummary(null, "AAPL"), null);
    assert.equal(tickerSeoSummary(rows, "  "), null);
  });

  it("says so when no yield exists", () => {
    const s = tickerSeoSummary(rows, "BRK.B");
    assert.ok(s);
    assert.match(tickerSeoSentence(s), /no ranked owner-earnings yield/);
  });
});

describe("sitemap helpers", () => {
  it("dedupes and sorts tickers", () => {
    assert.deepEqual(screenTickers(rows), ["AAPL", "BRK.B", "NONAME"]);
    assert.deepEqual(screenTickers(undefined), []);
  });

  it("lists static, sector, then ticker paths", () => {
    assert.deepEqual(sitemapPaths(["/sector/energy"], ["AAPL", "BRK.B"]), [
      "/",
      "/screen",
      "/sectors",
      "/sector/energy",
      "/AAPL",
      "/BRK.B",
    ]);
    assert.equal(tickerPath("BRK.B"), "/BRK.B");
  });
});

describe("normalizeTickerSegment file names (#321)", () => {
  it("rejects file-like segments so they do not redirect to a ticker", () => {
    for (const raw of ["robots.txt", "sitemap.xml", "favicon.ico", "x.json"]) {
      assert.equal(normalizeTickerSegment(raw), null, raw);
    }
  });

  it("keeps class-share tickers", () => {
    assert.equal(normalizeTickerSegment("brk.b"), "BRK.B");
    assert.equal(normalizeTickerSegment("CWEN.A"), "CWEN.A");
    assert.equal(normalizeTickerSegment("aapl"), "AAPL");
  });

  it("keeps 9-character alphanumeric segments", () => {
    assert.equal(normalizeTickerSegment("ABCDEFGHI"), "ABCDEFGHI");
  });

  it("rejects invalid percent-encoding", () => {
    assert.equal(normalizeTickerSegment("%E0%A4%A"), null);
  });
});
