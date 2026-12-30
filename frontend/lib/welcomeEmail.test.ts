import assert from "node:assert/strict";
import { describe, it } from "node:test";
import type { SectorRow } from "./sectorTable.ts";
import {
  WELCOME_CADENCE_NOTE,
  WELCOME_DEBT_NOTE,
  WELCOME_EMAIL_SITE_ORIGIN,
  WELCOME_EMAIL_SUBJECT,
  buildWelcomeEmail,
  pickTopNoDebtRow,
} from "./welcomeEmail.ts";

const LULU_ROW: SectorRow = {
  ticker: "LULU",
  name: "lululemon athletica inc.",
  oe_yield: 0.11088013333464951,
  oe_per_share: 10.66445122412659,
  payback_years: 9.018748173596439,
  ni_margin: 0.14830418779074583,
  debt_to_equity: 0,
  no_debt: true,
  debt_state: "zero",
  fy: 2026,
  sector: "Consumer Discretionary",
  sub_industry: "Apparel, Accessories & Luxury Goods",
  price: 96.18,
  price_as_of: "2026-12-28",
};

function makeSnapshot(rows: unknown[], extra: Record<string, unknown> = {}) {
  return {
    universe: "sp500",
    count: rows.length,
    built_at: "2026-12-29T04:19:04+00:00",
    price_as_of: "2026-12-28",
    stale: false,
    rows,
    ...extra,
  };
}

describe("pickTopNoDebtRow", () => {
  it("picks the highest oe_yield row that is debt-free and not Financials", () => {
    const snap = makeSnapshot([
      {
        ticker: "DEBT",
        name: "High Yield Debt Co",
        oe_yield: 0.25,
        oe_per_share: 25,
        price: 100,
        price_as_of: "2026-12-28",
        debt_state: "positive",
        debt_to_equity: 1.2,
        no_debt: false,
        fy: 2026,
        sector: "Industrials",
      },
      {
        ticker: "UNK",
        name: "Unknown Debt Co",
        oe_yield: 0.22,
        oe_per_share: 22,
        price: 100,
        price_as_of: "2026-12-28",
        debt_state: "unknown",
        debt_to_equity: null,
        no_debt: null,
        fy: 2026,
        sector: "Health Care",
      },
      {
        ticker: "NA",
        name: "Not Applicable Debt Co",
        oe_yield: 0.21,
        oe_per_share: 21,
        price: 100,
        price_as_of: "2026-12-28",
        debt_state: "n/a",
        debt_to_equity: null,
        no_debt: null,
        fy: 2026,
        sector: "Utilities",
      },
      {
        ticker: "BANK",
        name: "Zero Debt Bank",
        oe_yield: 0.2,
        oe_per_share: 20,
        price: 100,
        price_as_of: "2026-12-28",
        debt_state: "zero",
        debt_to_equity: 0,
        no_debt: true,
        fy: 2026,
        sector: "Financials",
      },
      {
        ticker: "NULLY",
        name: "Null Yield Co",
        oe_yield: null,
        oe_per_share: null,
        price: 100,
        price_as_of: "2026-12-28",
        debt_state: "zero",
        debt_to_equity: 0,
        no_debt: true,
        fy: 2026,
        sector: "Information Technology",
      },
      {
        ticker: "ALGN",
        name: "ALIGN TECHNOLOGY, INC.",
        oe_yield: 0.057688859550758684,
        oe_per_share: 8.4935307916582,
        price: 147.23,
        price_as_of: "2026-12-28",
        debt_state: "zero",
        debt_to_equity: 0,
        no_debt: true,
        fy: 2025,
        sector: "Health Care",
      },
      LULU_ROW,
    ]);

    const picked = pickTopNoDebtRow(snap);
    assert.ok(picked);
    assert.equal(picked.ticker, "LULU");
    assert.equal(picked.oe_yield, LULU_ROW.oe_yield);
  });

  it("falls back to snapshot price_as_of when a row omits it", () => {
    const rowWithoutDate = { ...LULU_ROW, price_as_of: null };
    const snap = makeSnapshot([rowWithoutDate], { price_as_of: "2026-12-27" });
    const picked = pickTopNoDebtRow(snap);
    assert.ok(picked);
    assert.equal(picked.price_as_of, "2026-12-27");
  });

  it("returns null for missing, malformed, stale, or empty-match snapshots", () => {
    assert.equal(pickTopNoDebtRow(null), null);
    assert.equal(pickTopNoDebtRow(undefined), null);
    assert.equal(pickTopNoDebtRow({ bad: true }), null);
    assert.equal(pickTopNoDebtRow(makeSnapshot([LULU_ROW], { stale: true })), null);
    assert.equal(
      pickTopNoDebtRow(
        makeSnapshot([
          { ...LULU_ROW, debt_state: "positive", no_debt: false },
          { ...LULU_ROW, ticker: "FIN", sector: "Financials" },
          { ...LULU_ROW, ticker: "NOY", oe_yield: null },
        ]),
      ),
      null,
    );
  });
});

describe("buildWelcomeEmail", () => {
  it("uses the one-click unsubscribe weekly cadence note", () => {
    assert.equal(
      WELCOME_CADENCE_NOTE,
      "LongMuch sends one email a week. Every weekly email has a one-click unsubscribe link.",
    );
  });

  it("renders html and text with all required pick details", () => {
    const { html, text } = buildWelcomeEmail(LULU_ROW);

    for (const part of [html, text]) {
      assert.match(part, /LULU/);
      assert.match(part, /lululemon athletica inc\./);
      assert.match(part, /11\.09%/);
      assert.match(part, /\$10\.66/);
      assert.match(part, /\$96\.18/);
      assert.match(part, /2026-12-28/);
      assert.match(part, /https:\/\/longmuch\.com\/LULU/);
      assert.ok(part.includes(WELCOME_DEBT_NOTE));
      assert.ok(part.includes(WELCOME_CADENCE_NOTE));
      assert.ok(!part.includes("Reply to this email to stop."));
    }
    assert.ok(
      html.includes(
        `<title>${WELCOME_EMAIL_SUBJECT.replaceAll("'", "&#39;")}</title>`,
      ),
    );
  });

  it("escapes HTML special characters in the company name", () => {
    const { html, text } = buildWelcomeEmail({
      ...LULU_ROW,
      ticker: "TEST",
      name: `AT&T <Labs> "One" 'Co'`,
    });

    assert.ok(html.includes("AT&amp;T &lt;Labs&gt; &quot;One&quot; &#39;Co&#39;"));
    assert.ok(!html.includes("<Labs>"));
    assert.ok(text.includes(`TEST - AT&T <Labs> "One" 'Co'`));
  });

  it("omits the pick section and debt caveat when row is null", () => {
    const { html, text } = buildWelcomeEmail(null);

    for (const part of [html, text]) {
      assert.match(part, /Welcome to LongMuch/);
      assert.ok(part.includes(WELCOME_EMAIL_SITE_ORIGIN));
      assert.ok(part.includes(WELCOME_CADENCE_NOTE));
      assert.ok(!part.includes("Reply to this email to stop."));
      assert.ok(!part.includes(WELCOME_DEBT_NOTE));
      assert.doesNotMatch(part, /OE yield:/);
      assert.doesNotMatch(part, /Top no-debt pick/);
    }
  });
});
