import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { ANALYZE_TIMEOUT_MESSAGE } from "../app/utils/analyze-error.ts";
import { fetchInitialAnalyze } from "./analyzeServer.ts";

describe("fetchInitialAnalyze", () => {
  it("returns ready view with uppercased ticker on 200 valid payload", async () => {
    const view = await fetchInitialAnalyze("AAPL", {
      fetchFn: async () =>
        new Response(
          JSON.stringify({
            ticker: " aapl ",
            years: ["2024"],
            rows: [{ metric: "Revenue", values: { "2024": "$100" } }],
          }),
          { status: 200, headers: { "content-type": "application/json" } },
        ),
    });
    assert.equal(view.kind, "ready");
    if (view.kind === "ready") {
      assert.equal(view.data.ticker, "AAPL");
      assert.deepEqual(view.data.years, ["2024"]);
      assert.equal(view.data.rows.length, 1);
    }
  });

  it("returns product error message on 404 unknown ticker", async () => {
    const view = await fetchInitialAnalyze("ZZZZ", {
      fetchFn: async () =>
        new Response(JSON.stringify({ detail: "Unknown ticker: ZZZZ" }), {
          status: 404,
          headers: { "content-type": "application/json" },
        }),
    });
    assert.deepEqual(view, {
      kind: "error",
      message: "We couldn’t find that ticker (ZZZZ). Check the symbol and try again.",
    });
  });

  it("returns timeout message on 504 upstream error", async () => {
    const view = await fetchInitialAnalyze("AAPL", {
      fetchFn: async () =>
        new Response(JSON.stringify({ error: "upstream timeout" }), {
          status: 504,
          headers: { "content-type": "application/json" },
        }),
    });
    assert.deepEqual(view, {
      kind: "error",
      message: ANALYZE_TIMEOUT_MESSAGE,
    });
  });

  it("returns timeout message when upstream aborts on all attempts", async () => {
    let calls = 0;
    const view = await fetchInitialAnalyze("AAPL", {
      maxAttempts: 2,
      fetchFn: async () => {
        calls += 1;
        throw new DOMException("aborted", "TimeoutError");
      },
    });
    assert.equal(calls, 2);
    assert.deepEqual(view, {
      kind: "error",
      message: ANALYZE_TIMEOUT_MESSAGE,
    });
  });

  it("returns timeout message when backend is unreachable", async () => {
    const view = await fetchInitialAnalyze("AAPL", {
      fetchFn: async () => {
        throw new Error("ECONNREFUSED");
      },
    });
    assert.deepEqual(view, {
      kind: "error",
      message: ANALYZE_TIMEOUT_MESSAGE,
    });
  });

  it("returns empty metric table error when rows or years are empty", async () => {
    const view = await fetchInitialAnalyze("AAPL", {
      fetchFn: async () =>
        new Response(JSON.stringify({ ticker: "AAPL", years: [], rows: [] }), {
          status: 200,
          headers: { "content-type": "application/json" },
        }),
    });
    assert.deepEqual(view, {
      kind: "error",
      message: "Backend returned no metric table",
    });
  });
});
