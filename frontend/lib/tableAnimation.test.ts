import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import fc from "fast-check";
import { cellDelayMs } from "./tableAnimation.ts";

const frontendDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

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

  it("returns a finite integer in [0, 360] for arbitrary numbers and stays non-decreasing in the first band", () => {
    fc.assert(
      fc.property(
        fc.double({ noDefaultInfinity: false, noNaN: false }),
        fc.double({ noDefaultInfinity: false, noNaN: false }),
        (row, col) => {
          const delay = cellDelayMs(row, col);
          assert.equal(Number.isFinite(delay), true);
          assert.equal(Number.isInteger(delay), true);
          assert.ok(delay >= 0 && delay <= 360);
        },
      ),
    );
    fc.assert(
      fc.property(
        fc.integer({ min: 0, max: 6 }),
        fc.integer({ min: 0, max: 4 }),
        (row, col) => {
          assert.ok(cellDelayMs(row + 1, col) >= cellDelayMs(row, col));
          assert.ok(cellDelayMs(row, col + 1) >= cellDelayMs(row, col));
        },
      ),
    );
  });
});

describe("loading animation budget (#218)", () => {
  it("drops @property spinner rules and animates only transform/opacity", () => {
    const css = fs.readFileSync(path.join(frontendDir, "app/globals.css"), "utf8");
    assert.equal(css.includes("@property"), false, "globals.css must not define @property rules");
    assert.equal(css.includes("background-position"), false, "shimmer must not animate background-position");
    assert.equal(css.includes("filter:"), false, "reveal must not animate filter");

    const reducedMatch = css.match(/@media\s*\(prefers-reduced-motion:\s*reduce\)\s*\{([\s\S]*)\}\s*$/);
    assert.ok(reducedMatch, "prefers-reduced-motion: reduce block must exist");
    const reducedBlock = reducedMatch[1];
    assert.match(reducedBlock, /progress\.lm-spinner:indeterminate[\s\S]*animation:\s*none/);
    assert.match(reducedBlock, /\.lm-skeleton-bar[\s\S]*animation:\s*none/);
    assert.match(reducedBlock, /\.lm-cell-reveal[\s\S]*animation:\s*none/);
  });

  it("shares one skeleton animation without per-cell delay and keeps a11y markers", () => {
    const tableSrc = fs.readFileSync(
      path.join(frontendDir, "app/components/data-table.tsx"),
      "utf8",
    );
    assert.ok(tableSrc.includes('className="sr-only">—</span>'), "must keep sr-only em-dash fallback");
    assert.equal(
      /className="lm-skeleton-bar"[^>]*style=\{delayStyle\}/.test(tableSrc),
      false,
      "skeleton bars must not use per-cell delayStyle",
    );

    const analyzeSrc = fs.readFileSync(
      path.join(frontendDir, "app/analyze-page.tsx"),
      "utf8",
    );
    assert.ok(analyzeSrc.includes("startTransition"), "AnalyzePage must defer non-urgent flow updates with startTransition");
    assert.ok(
      analyzeSrc.includes('<progress aria-label="Loading" className="lm-spinner'),
      "AnalyzePage must keep <progress aria-label=\"Loading\" className=\"lm-spinner...\">",
    );
  });
});
