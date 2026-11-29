import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { cellDelayMs } from "./tableAnimation.ts";

describe("cellDelayMs", () => {
  it("always returns a finite integer between 0 and 360 inclusive", () => {
    for (let row = 0; row < 20; row += 1) {
      for (let col = 0; col < 15; col += 1) {
        const delay = cellDelayMs(row, col);
        assert.equal(Number.isFinite(delay), true);
        assert.equal(Number.isInteger(delay), true);
        assert.ok(delay >= 0, `expected delay >= 0, got ${delay}`);
        assert.ok(delay <= 360, `expected delay <= 360, got ${delay}`);
      }
    }
  });

  it("progresses diagonally across adjacent rows and columns in the first band", () => {
    assert.equal(cellDelayMs(0, 0), 0);
    assert.ok(cellDelayMs(1, 0) > cellDelayMs(0, 0));
    assert.ok(cellDelayMs(0, 1) > cellDelayMs(0, 0));
    assert.ok(cellDelayMs(1, 1) > cellDelayMs(1, 0));
    assert.ok(cellDelayMs(1, 1) > cellDelayMs(0, 1));
    assert.notEqual(cellDelayMs(1, 0), cellDelayMs(0, 1));
  });

  it("clamps negative indices safely to 0", () => {
    assert.equal(cellDelayMs(-1, 0), cellDelayMs(0, 0));
    assert.equal(cellDelayMs(0, -3), cellDelayMs(0, 0));
    assert.equal(cellDelayMs(-5, -2), cellDelayMs(0, 0));
    assert.equal(cellDelayMs(-4, 2), cellDelayMs(0, 2));
    assert.equal(cellDelayMs(2, -4), cellDelayMs(2, 0));
  });

  it("clamps non-finite indices safely to 0", () => {
    assert.equal(cellDelayMs(Number.NaN, 0), 0);
    assert.equal(cellDelayMs(0, Number.NaN), 0);
    assert.equal(cellDelayMs(Number.POSITIVE_INFINITY, 2), cellDelayMs(0, 2));
    assert.equal(cellDelayMs(2, Number.NEGATIVE_INFINITY), cellDelayMs(2, 0));
  });
});
