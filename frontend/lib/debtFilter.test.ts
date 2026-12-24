import assert from "node:assert/strict";
import { describe, it } from "node:test";
import {
  FINANCIALS_SECTOR,
  debtCaveat,
  debtFilterSummary,
  isDebtFree,
  isFinancialsSector,
  parseDebtNone,
} from "./debtFilter.ts";

describe("debtFilter", () => {
  it("keeps zero and drops positive, unknown, and n/a", () => {
    assert.equal(isDebtFree({ debt_state: "zero" }), true);
    assert.equal(isDebtFree({ debt_state: "positive" }), false);
    assert.equal(isDebtFree({ debt_state: "unknown" }), false);
    assert.equal(isDebtFree({ debt_state: "n/a" }), false);
  });

  it("parses ?debt=none case-insensitively", () => {
    assert.equal(parseDebtNone("none"), true);
    assert.equal(parseDebtNone(" NONE "), true);
    assert.equal(parseDebtNone("all"), false);
    assert.equal(parseDebtNone(null), false);
    assert.equal(parseDebtNone(undefined), false);
  });

  it("identifies the Financials sector", () => {
    assert.equal(isFinancialsSector(FINANCIALS_SECTOR), true);
    assert.equal(isFinancialsSector("Financials"), true);
    assert.equal(isFinancialsSector("Information Technology"), false);
    assert.equal(isFinancialsSector(null), false);
  });

  it("summarizes filtered rows and unknown exclusions", () => {
    const rows = [
      { id: "a", debt_state: "zero" as const },
      { id: "b", debt_state: "positive" as const },
      { id: "c", debt_state: "unknown" as const },
      { id: "d", debt_state: "n/a" as const },
      { id: "e", debt_state: "unknown" as const },
    ];
    const on = debtFilterSummary(rows, true);
    assert.deepEqual(on.shown.map((r) => r.id), ["a"]);
    assert.equal(on.total, 5);
    assert.equal(on.unknownExcluded, 2);

    const off = debtFilterSummary(rows, false);
    assert.equal(off.shown.length, 5);
    assert.equal(off.total, 5);
    assert.equal(off.unknownExcluded, 2);
  });

  it("formats the shared caveat string", () => {
    assert.equal(
      debtCaveat(14),
      "debt-free per reported XBRL; 14 unknown excluded; financials excluded",
    );
  });
});
