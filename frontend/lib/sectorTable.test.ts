import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { readFileSync } from "node:fs";
import {
  byOeYield, GICS_SECTORS, groupForTicker, groupHeading, groupRows, indexLabel, oeYieldCell, parseScreenIndex,
  parseSectorRow, parseSectorScope, parseSectorSnapshot, resolveSlug, sectorCells,
  sectorOwnMissingNote, sectorSlug, groupCountNote, sectorTableHeading, sectorTableNote,
  sliceSnapshotByIndex, tickerIndex, topByGicsSector, debtCell, debtCellClassName, priceCell, SECTOR_TABLE_HEADERS,
  sectorTableData, sectorTopData,
  DEBT_CELL_INDEX, DEBT_TOOLTIP_NA, DEBT_TOOLTIP_UNKNOWN, DEBT_TOOLTIP_NO_EQUITY,
  type SectorRow,
} from "./sectorTable.ts";

const row = (ticker: string, oe: number | null, sub: string, sector: string, extra: Partial<SectorRow> = {}): SectorRow => ({
  ticker, name: `${ticker} Inc`, oe_yield: oe, payback_years: null, ni_margin: null,
  debt_to_equity: null, no_debt: null, debt_state: "unknown", fy: 2025, sector, sub_industry: sub, ...extra,
});
const HW = "Technology Hardware, Storage & Peripherals";
const IT = "Information Technology";
const rows = [
  row("AAPL", 0.03, HW, IT), row("DELL", 0.08, HW, IT), row("MSFT", 0.025, "Systems Software", IT),
  row("XOM", 0.06, "Integrated Oil & Gas", "Energy"),
];

describe("sectorSlug", () => {
  it("slugs names with & and commas", () => {
    assert.equal(sectorSlug(HW), "technology-hardware-storage-and-peripherals");
    assert.equal(sectorSlug(IT), "information-technology");
  });
});

describe("groupRows", () => {
  it("sorts by OE yield and caps", () => {
    const g = groupRows(rows, "sector", IT, 2);
    assert.deepEqual(g.rows.map((r) => r.ticker), ["DELL", "AAPL"]);
    assert.equal(g.total, 3);
    assert.equal(groupCountNote(g), "Top 2 of 3 names");
  });
});

describe("resolveSlug", () => {
  it("prefers sub-industry, then sector, else null", () => {
    assert.equal(resolveSlug(rows, "technology-hardware-storage-and-peripherals")?.level, "sub_industry");
    const sec = resolveSlug(rows, "information-technology");
    assert.equal(sec?.level, "sector");
    assert.equal(sec?.total, 3);
    assert.equal(resolveSlug(rows, "nope"), null);
  });
});

describe("ticker page headings (#64)", () => {
  it("names the GICS universe on the ticker page and keeps the sector page heading", () => {
    const sub = groupForTicker(rows, "AAPL", null, null)!;
    assert.equal(sectorTableHeading("ticker", sub), `S&P 500 peers — ${HW}`);
    assert.equal(sectorTableHeading("slug", sub), groupHeading(sub));
    const wide = groupForTicker(rows, "ZZZ", "Nothing Here", "Energy")!;
    assert.equal(sectorTableHeading("ticker", wide), "S&P 500 peers — Energy");
    assert.equal(
      sectorTableNote(sub, "2026-10-26"),
      `${groupCountNote(sub)} · daily snapshot, prices as of 2026-10-26`,
    );
    assert.equal(sectorTableNote(sub, null), `${groupCountNote(sub)} · daily snapshot`);
  });
  it("keeps sector-widen-link and drops sector-page-link", () => {
    const src = readFileSync(new URL("../app/sector-table.tsx", import.meta.url), "utf8");
    assert.match(src, /data-testid="sector-widen-link"/);
    assert.equal(src.includes("sector-page-link"), false);
    assert.equal(src.includes("Open table"), false);
  });
});

describe("groupForTicker", () => {
  it("uses the ticker's sub-industry", () => {
    const g = groupForTicker(rows, "aapl", null, null);
    assert.equal(g?.name, HW);
    assert.equal(g?.sector, IT);
  });
  it("falls back to sector when the sub-industry has no rows", () => {
    assert.equal(groupForTicker(rows, "ZZZ", "Nothing Here", "Energy")?.level, "sector");
  });
});

describe("parse and cells", () => {
  it("formats columns and dashes unknowns", () => {
    const r = parseSectorRow({ ticker: "jpm", name: "JPMorgan", oe_yield: 0.05, fy: 2025, payback_years: 20,
      ni_margin: 0.165, debt_to_equity: null, no_debt: null, sector: "Financials", sub_industry: "Diversified Banks" });
    assert.ok(r);
    assert.deepEqual(sectorCells(r), ["JPMorgan", "—", "5.0%", "20.0", "16.5%", "—", "2025"]);
    assert.equal(priceCell(r).title, "no price in snapshot");
    assert.equal(parseSectorRow({ ticker: "X" }), null);
  });
  it("formats price with and without an as-of date", () => {
    const dated = parseSectorRow({
      ticker: "aapl", name: "Apple", fy: 2025, price: 99.09, price_as_of: "2026-10-15",
    });
    assert.equal(dated?.price, 99.09);
    assert.equal(dated?.price_as_of, "2026-10-15");
    assert.equal(priceCell(dated!).text, "$99.09 Oct 15");
    const bare = parseSectorRow({ ticker: "aapl", fy: 2025, price: 10.5, price_as_of: "" });
    assert.equal(bare?.price_as_of, null);
    assert.equal(priceCell(bare!).text, "$10.50");
    assert.equal(priceCell(bare!).asOf, null);
  });
  it("renders null fy as a dash (#56)", () => {
    const r = row("X", 0.02, HW, IT, { fy: null });
    assert.equal(sectorCells(r)[6], "—");
  });
});

describe("blank OE yields (#52)", () => {
  const fin = [
    row("JPM", null, "Diversified Banks", "Financials", { ni_margin: 0.157 }),
    row("BAC", 0.025, "Diversified Banks", "Financials"),
    row("AAA", null, "Diversified Banks", "Financials"),
    ...Array.from({ length: 45 }, (_, i) => row(`F${i}`, 0.01 + i / 1000, "Regional Banks", "Financials")),
  ];
  it("keeps rows with a null OE yield, sorted last by ticker", () => {
    const r = parseSectorRow({ ticker: "JPM", oe_yield: null, fy: 2025 });
    assert.equal(r?.oe_yield, null);
    assert.equal(sectorCells(r!)[2], "—");
    const g = groupRows(fin, "sub_industry", "Diversified Banks");
    assert.deepEqual(g.rows.map((x) => x.ticker), ["BAC", "AAA", "JPM"]);
  });
  it("standalone sector pages are not capped", () => {
    const g = resolveSlug(fin, "financials");
    assert.equal(g?.rows.length, 48);
    assert.ok(g?.rows.some((x) => x.ticker === "JPM"));
  });
  it("a capped ticker-page group still shows its own row", () => {
    const g = groupRows(fin, "sector", "Financials", 40, "jpm");
    assert.equal(g.rows.length, 40);
    assert.equal(g.rows[39].ticker, "JPM");
  });
});

describe("D/E cell folds no-debt (#51)", () => {
  it("drops the No debt column", () => {
    assert.ok(!SECTOR_TABLE_HEADERS.includes("No debt"));
    assert.equal(SECTOR_TABLE_HEADERS[6], "Debt / equity");
    assert.equal(DEBT_CELL_INDEX, SECTOR_TABLE_HEADERS.indexOf("Debt / equity") - 1);
    assert.equal(SECTOR_TABLE_HEADERS[2], "Price");
  });
  it("ratio with debt, 0 (no debt) only with evidence, dash plus tooltip otherwise", () => {
    const base = row("X", 0.02, HW, IT);
    assert.deepEqual(debtCell({ ...base, debt_state: "positive", debt_to_equity: 1.338 }), { text: "1.34", title: null });
    assert.equal(debtCell({ ...base, debt_state: "zero", debt_to_equity: 0 }).text, "0 (no debt)");
    assert.deepEqual(debtCell({ ...base, debt_state: "n/a", debt_to_equity: 0.18 }), { text: "—", title: DEBT_TOOLTIP_NA });
    assert.deepEqual(debtCell({ ...base, debt_state: "unknown" }), { text: "—", title: DEBT_TOOLTIP_UNKNOWN });
    assert.deepEqual(debtCell({ ...base, debt_state: "positive", debt_to_equity: null }), { text: "—", title: DEBT_TOOLTIP_NO_EQUITY });
  });
  it("omits dotted underline on bare-dash debt cells while keeping cursor-help", () => {
    const base = row("X", 0.02, HW, IT);
    const ratio = debtCell({ ...base, debt_state: "positive", debt_to_equity: 1.338 });
    assert.equal(debtCellClassName(ratio.title, ratio.text), undefined);
    const zero = debtCell({ ...base, debt_state: "zero", debt_to_equity: 0 });
    assert.equal(debtCellClassName(zero.title, zero.text), "cursor-help underline decoration-dotted underline-offset-4");
    const dash = debtCell({ ...base, debt_state: "unknown" });
    assert.equal(debtCellClassName(dash.title, dash.text), "cursor-help");
  });
  it("parses debt_state, falling back to no_debt for older seeds", () => {
    assert.equal(parseSectorRow({ ticker: "JPM", fy: 2025, debt_state: "n/a" })?.debt_state, "n/a");
    assert.equal(parseSectorRow({ ticker: "OLD", fy: 2025, no_debt: true })?.debt_state, "zero");
    assert.equal(parseSectorRow({ ticker: "OLD", fy: 2025 })?.debt_state, "unknown");
  });
});

describe("parseSectorSnapshot and sectorOwnMissingNote (#88)", () => {
  it("rejects non-object bodies or payloads without a rows array", () => {
    assert.equal(parseSectorSnapshot(null), null);
    assert.equal(parseSectorSnapshot([]), null);
    assert.equal(parseSectorSnapshot({ excluded: [] }), null);
  });

  it("parses rows, excluded tickers, and legacy snapshots without excluded", () => {
    const withExcluded = parseSectorSnapshot({
      built_at: "2026-11-23T13:20:30+00:00",
      price_as_of: "2026-11-20",
      excluded: [
        { ticker: " hona ", reason: "no SEC annual us-gaap facts" },
        { ticker: "", reason: "ignored" },
        { ticker: "VYLR" },
      ],
      rows: [{ ticker: "aapl", fy: 2025, sector: IT, sub_industry: HW }],
    });
    assert.ok(withExcluded);
    assert.equal(withExcluded.hasExcludedList, true);
    assert.equal(withExcluded.builtAt, "2026-11-23T13:20:30+00:00");
    assert.equal(withExcluded.priceAsOf, "2026-11-20");
    assert.deepEqual(withExcluded.excluded, [
      { ticker: "HONA", reason: "no SEC annual us-gaap facts" },
      { ticker: "VYLR", reason: null },
    ]);
    assert.equal(withExcluded.rows.map((r) => r.ticker).join(","), "AAPL");

    const legacy = parseSectorSnapshot({
      rows: [{ ticker: "AAPL", fy: 2025, sector: IT, sub_industry: HW }],
    });
    assert.ok(legacy);
    assert.equal(legacy.hasExcludedList, false);
    assert.deepEqual(legacy.excluded, []);
  });

  it("returns the missing note only when the ticker is in snap.excluded", () => {
    const snap = parseSectorSnapshot({
      rows: [
        { ticker: "AAPL", fy: 2025, sector: IT, sub_industry: HW },
        { ticker: "DELL", fy: 2025, sector: IT, sub_industry: HW },
        { ticker: "RL", fy: 2025, sector: "Consumer Discretionary", sub_industry: "Apparel, Accessories & Luxury Goods" },
      ],
      excluded: [{ ticker: "HONA", reason: "no SEC annual facts" }],
    })!;
    const group = groupForTicker(snap.rows, "LEVI", "Apparel, Accessories & Luxury Goods", "Consumer Discretionary")!;

    assert.equal(sectorOwnMissingNote(snap, group, "aapl"), null);
    assert.equal(
      sectorOwnMissingNote(snap, group, "hona"),
      "HONA is not in the snapshot: no SEC annual facts or no price for it.",
    );
    assert.equal(sectorOwnMissingNote(snap, group, "LEVI"), null);
    assert.equal(sectorOwnMissingNote(snap, group, null), null);
    assert.equal(sectorOwnMissingNote(snap, group, "  "), null);

    const legacySnap = parseSectorSnapshot({ rows: snap.rows })!;
    assert.equal(sectorOwnMissingNote(legacySnap, group, "HONA"), null);
  });
});

describe("S&P 1500 index helpers (#150)", () => {
  it("parses screen index, sector scope, and labels", () => {
    assert.equal(parseScreenIndex(null), "sp500");
    assert.equal(parseScreenIndex("bogus"), "sp500");
    assert.equal(parseScreenIndex(" SP400 "), "sp400");
    assert.equal(parseScreenIndex("sp600"), "sp600");
    assert.equal(parseScreenIndex("sp1500"), "sp1500");

    assert.equal(parseSectorScope("sp500"), "sp500");
    assert.equal(parseSectorScope("sp1500"), "sp1500");
    assert.equal(parseSectorScope("sp400"), null);
    assert.equal(parseSectorScope(null), null);

    assert.equal(indexLabel("sp500"), "S&P 500");
    assert.equal(indexLabel("sp400"), "S&P 400");
    assert.equal(indexLabel("sp600"), "S&P 600");
    assert.equal(indexLabel("sp1500"), "S&P 1500");
  });

  it("looks up tickerIndex across rows and excluded entries", () => {
    const snap = parseSectorSnapshot({
      universe: "sp1500",
      rows: [
        { ticker: "AAPL", fy: 2025, index: "sp500" },
        { ticker: "MIDX", fy: 2025, index: "sp400" },
      ],
      excluded: [{ ticker: "SMLX", reason: "no price", index: "sp600" }],
    })!;
    assert.equal(tickerIndex(snap, "aapl"), "sp500");
    assert.equal(tickerIndex(snap, "MIDX"), "sp400");
    assert.equal(tickerIndex(snap, "smlx"), "sp600");
    assert.equal(tickerIndex(snap, "UNKN"), null);
  });

  it("slices sp1500 snapshot by index and preserves legacy sp500 fallback snapshots", () => {
    const sp1500 = parseSectorSnapshot({
      universe: "sp1500",
      count: 3,
      ranked: 2,
      skipped: 2,
      rows: [
        { ticker: "AAPL", fy: 2025, price: 200, oe_yield: 0.03, index: "sp500" },
        { ticker: "MIDX", fy: 2025, price: 50, oe_yield: 0.05, index: "sp400" },
        { ticker: "BANK", fy: 2025, price: 30, oe_yield: null, index: "sp400" },
      ],
      excluded: [
        { ticker: "HONA", reason: "no facts", index: "sp500" },
        { ticker: "SMLX", reason: "no facts", index: "sp600" },
      ],
    })!;

    assert.equal(sliceSnapshotByIndex(sp1500, "sp1500"), sp1500);

    const sp400 = sliceSnapshotByIndex(sp1500, "sp400");
    assert.equal(sp400.universe, "sp400");
    assert.deepEqual(sp400.rows.map((r) => r.ticker), ["MIDX", "BANK"]);
    assert.equal(sp400.count, 2);
    assert.equal(sp400.ranked, 1);
    assert.equal(sp400.skipped, 0);

    const sp600 = sliceSnapshotByIndex(sp1500, "sp600");
    assert.equal(sp600.count, 0);
    assert.equal(sp600.skipped, 1);
    assert.deepEqual(sp600.excluded.map((e) => e.ticker), ["SMLX"]);

    const legacySp500 = parseSectorSnapshot({
      universe: "sp500",
      rows: [{ ticker: "AAPL", fy: 2025, price: 200, oe_yield: 0.03 }],
    })!;
    assert.equal(sliceSnapshotByIndex(legacySp500, "sp500"), legacySp500);
    assert.equal(sliceSnapshotByIndex(legacySp500, "sp1500"), legacySp500);
  });

  it("aligns byOeYield with oe_yield_cons so the group cap matches conservative sort", () => {
    const a = row("HIGH_AVG", 0.25, HW, IT, { oe_yield_cons: 0.02 });
    const b = row("HIGH_CONS", 0.05, HW, IT, { oe_yield_cons: 0.15 });
    assert.ok(byOeYield(b, a) < 0);
    const capped = groupRows([a, b], "sector", IT, 1);
    assert.deepEqual(capped.rows.map((r) => r.ticker), ["HIGH_CONS"]);
  });

  it("formats sectorTableHeading for sp500 and sp1500 scopes", () => {
    const g = groupForTicker(rows, "AAPL", null, null)!;
    assert.equal(sectorTableHeading("ticker", g, "sp1500"), `S&P 1500 peers — ${HW}`);
    assert.equal(
      sectorTableHeading("slug", g, "sp1500"),
      `${HW} (GICS sub-industry) · S&P 1500, by OE yield`,
    );
  });

  it("filters sectorOwnMissingNote excluded entries by active scope", () => {
    const snap = parseSectorSnapshot({
      universe: "sp1500",
      rows: [{ ticker: "AAPL", fy: 2025, sector: IT, sub_industry: HW, index: "sp500" }],
      excluded: [
        { ticker: "HONA", reason: "no facts", index: "sp500" },
        { ticker: "MIDEXCL", reason: "no facts", index: "sp400" },
        { ticker: "SMLEXCL", reason: "no facts", index: "sp600" },
      ],
    })!;
    const group = groupForTicker(snap.rows, "AAPL", HW, IT)!;

    assert.equal(
      sectorOwnMissingNote(snap, group, "HONA", "sp500"),
      "HONA is not in the snapshot: no SEC annual facts or no price for it.",
    );
    assert.equal(sectorOwnMissingNote(snap, group, "MIDEXCL", "sp500"), null);
    assert.equal(sectorOwnMissingNote(snap, group, "SMLEXCL", "sp500"), null);
    assert.equal(
      sectorOwnMissingNote(snap, group, "MIDEXCL", "sp1500"),
      "MIDEXCL is not in the snapshot: no SEC annual facts or no price for it.",
    );
    assert.equal(
      sectorOwnMissingNote(snap, group, "SMLEXCL", "sp1500"),
      "SMLEXCL is not in the snapshot: no SEC annual facts or no price for it.",
    );
  });

  it("parses sic_names lookup from snapshot payload", () => {
    const snap = parseSectorSnapshot({
      universe: "sp1500",
      rows: [{ ticker: "AAPL", fy: 2025, sector: IT, sub_industry: HW, sic: 3571 }],
      sic_names: { "3571": "Electronic Computers" },
    })!;
    assert.equal(snap.sicNames?.["3571"], "Electronic Computers");
  });
});

describe("topByGicsSector (#211)", () => {
  it("picks the same top name per group as resolveSlug under conservative OE yield", () => {
    const mixed: SectorRow[] = [
      row("AAPL", 0.09, HW, IT, { oe_yield_cons: 0.02 }),
      row("DELL", 0.05, HW, IT, { oe_yield_cons: 0.05 }),
      row("XOM", 0.06, "Integrated Oil & Gas", "Energy", { oe_yield_cons: 0.06 }),
    ];
    const entries = topByGicsSector(mixed, "sp500");
    assert.equal(entries.length, GICS_SECTORS.length);

    const itEntry = entries.find((e) => e.sector === IT)!;
    assert.equal(itEntry.top?.ticker, resolveSlug(mixed, "information-technology")!.rows[0].ticker);
    assert.equal(itEntry.top?.ticker, "DELL");
    assert.equal(itEntry.href, "/sector/information-technology");

    const energyEntry = entries.find((e) => e.sector === "Energy")!;
    assert.equal(energyEntry.top?.ticker, "XOM");
    assert.equal(energyEntry.href, "/sector/energy");
  });

  it("handles ties, null yields, and empty groups cleanly", () => {
    const edgeRows: SectorRow[] = [
      row("ZBRA", 0.05, HW, IT, { oe_yield_cons: 0.04 }),
      row("ACME", 0.05, HW, IT, { oe_yield_cons: 0.04 }),
      row("NULL1", null, "Oil", "Energy", { oe_yield_cons: null }),
      row("GOOD", 0.03, "Oil", "Energy", { oe_yield_cons: 0.03 }),
      row("BETA", null, "Banks", "Financials", { oe_yield_cons: null }),
      row("ALFA", null, "Banks", "Financials", { oe_yield_cons: null }),
    ];
    const entries = topByGicsSector(edgeRows, "sp1500");

    const itEntry = entries.find((e) => e.sector === IT)!;
    assert.equal(itEntry.top?.ticker, "ACME");
    assert.equal(itEntry.href, "/sector/information-technology?index=sp1500");

    const energyEntry = entries.find((e) => e.sector === "Energy")!;
    assert.equal(energyEntry.top?.ticker, "GOOD");

    const finEntry = entries.find((e) => e.sector === "Financials")!;
    assert.equal(finEntry.top?.ticker, "ALFA");
    assert.equal(oeYieldCell(finEntry.top!), "—");

    const utilsEntry = entries.find((e) => e.sector === "Utilities")!;
    assert.equal(utilsEntry.top, null);
    assert.equal(utilsEntry.total, 0);
    assert.equal(utilsEntry.href, "/sector/utilities?index=sp1500");
  });

  it("filters debt-free rows before picking the top name and excludes Financials when debtNone is true", () => {
    const mixed: SectorRow[] = [
      row("DEBT", 0.12, HW, IT, { debt_state: "positive", oe_yield_cons: 0.12 }),
      row("UNKN", 0.11, HW, IT, { debt_state: "unknown", oe_yield_cons: 0.11 }),
      row("ZERO", 0.04, HW, IT, { debt_state: "zero", oe_yield_cons: 0.04 }),
      row("XOM", 0.08, "Oil", "Energy", { debt_state: "positive", oe_yield_cons: 0.08 }),
      row("BANK", 0.05, "Banks", "Financials", { debt_state: "zero", oe_yield_cons: 0.05 }),
    ];
    const entries = topByGicsSector(mixed, "sp1500", GICS_SECTORS, { debtNone: true });
    assert.equal(entries.length, GICS_SECTORS.length - 1);
    assert.equal(entries.some((e) => e.sector === "Financials"), false);

    const itEntry = entries.find((e) => e.sector === IT)!;
    assert.equal(itEntry.top?.ticker, "ZERO");
    assert.equal(itEntry.total, 1);
    assert.equal(itEntry.href, "/sector/information-technology?index=sp1500&debt=none");

    const energyEntry = entries.find((e) => e.sector === "Energy")!;
    assert.equal(energyEntry.top, null);
    assert.equal(energyEntry.total, 0);
  });
});

describe("sectorTableData and sectorTopData (#175)", () => {
  const sp1500 = parseSectorSnapshot({
    universe: "sp1500",
    price_as_of: "2026-12-07",
    rows: [
      { ticker: "AAPL", fy: 2025, oe_yield: 0.03, sector: IT, sub_industry: HW, index: "sp500" },
      { ticker: "DELL", fy: 2025, oe_yield: 0.08, sector: IT, sub_industry: HW, index: "sp500" },
      { ticker: "MIDX", fy: 2025, oe_yield: 0.09, sector: IT, sub_industry: HW, index: "sp400" },
    ],
    excluded: [{ ticker: "SMLX", reason: "no facts", index: "sp600" }],
  })!;
  const slug = "technology-hardware-storage-and-peripherals";

  it("builds both peer universes for a slug and keeps the page scope as the default", () => {
    const data = sectorTableData(sp1500, { kind: "slug", slug, initialScope: "sp1500" });
    assert.equal(data.kind, "slug");
    assert.equal(data.current, null);
    assert.equal(data.defaultScope, "sp1500");
    assert.equal(data.priceAsOf, "2026-12-07");
    assert.deepEqual(data.scopes.sp500.group?.rows.map((r) => r.ticker), ["DELL", "AAPL"]);
    assert.deepEqual(data.scopes.sp1500?.group?.rows.map((r) => r.ticker), ["MIDX", "DELL", "AAPL"]);
    assert.equal(data.scopes.sp500.ownMissingNote, null);
  });

  it("defaults a mid or small cap ticker to S&P 1500 and notes an excluded ticker", () => {
    assert.equal(
      sectorTableData(sp1500, { kind: "ticker", ticker: "midx", subIndustry: null, sector: null }).defaultScope,
      "sp1500",
    );
    const aapl = sectorTableData(sp1500, { kind: "ticker", ticker: "aapl", subIndustry: null, sector: null });
    assert.equal(aapl.current, "AAPL");
    assert.equal(aapl.defaultScope, "sp500");
    const smlx = sectorTableData(sp1500, { kind: "ticker", ticker: "SMLX", subIndustry: HW, sector: IT });
    assert.equal(smlx.scopes.sp500.ownMissingNote, null);
    assert.equal(
      smlx.scopes.sp1500?.ownMissingNote,
      "SMLX is not in the snapshot: no SEC annual facts or no price for it.",
    );
  });

  it("offers only S&P 500 for a legacy snapshot and no group without a snapshot", () => {
    const legacy = parseSectorSnapshot({
      universe: "sp500",
      rows: [{ ticker: "AAPL", fy: 2025, oe_yield: 0.03, sector: IT, sub_industry: HW }],
    })!;
    const data = sectorTableData(legacy, { kind: "slug", slug, initialScope: "sp1500" });
    assert.equal(data.scopes.sp1500, undefined);
    assert.equal(data.scopes.sp500.group?.rows.length, 1);
    const missing = sectorTableData(null, { kind: "slug", slug, initialScope: "sp500" });
    assert.deepEqual(missing.scopes, { sp500: { group: null, ownMissingNote: null } });
  });

  it("matches topByGicsSector per scope for /sectors", () => {
    const data = sectorTopData(sp1500);
    assert.equal(data.priceAsOf, "2026-12-07");
    assert.deepEqual(data.scopes.sp500, topByGicsSector(sliceSnapshotByIndex(sp1500, "sp500").rows, "sp500"));
    const itTop = data.scopes.sp1500?.find((e) => e.sector === IT);
    assert.equal(itTop?.top?.ticker, "MIDX");
    assert.equal(itTop?.href, "/sector/information-technology?index=sp1500");
  });
});
