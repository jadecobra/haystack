import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { analyzeErrorMessage } from "../app/utils/analyze-error.ts";

describe("analyzeErrorMessage (#199)", () => {
  it("shows the unknown-ticker message when ticker is not found", () => {
    const message = analyzeErrorMessage({
      raw: { detail: "unknown ticker / no CIK for ZZZZQ" },
      ticker: "ZZZZQ",
    });
    assert.equal(
      message,
      "We couldn’t find that ticker (ZZZZQ). Check the symbol and try again.",
    );
  });

  it("shows the missing 10-K message when ticker is found without annual 10-K facts", () => {
    const message = analyzeErrorMessage({
      raw: { detail: "ticker found, no annual 10-K facts for HONA" },
      ticker: "HONA",
    });
    assert.equal(message, "Annual 10-K data is not available for HONA.");
    assert.doesNotMatch(message, /couldn’t find that ticker/i);
  });

  it("keeps the missing 10-K message when a legacy detail includes no annual us-gaap facts", () => {
    const message = analyzeErrorMessage({
      raw: { detail: "unknown ticker / no annual us-gaap facts for HONA" },
      ticker: "HONA",
    });
    assert.equal(message, "Annual 10-K data is not available for HONA.");
  });
});
