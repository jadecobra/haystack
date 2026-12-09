import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { parseSicQuery } from "./screenSic.ts";

describe("screen SIC filter", () => {
  it("parses a SIC query and ignores other values", () => {
    assert.equal(parseSicQuery("3571"), 3571);
    assert.equal(parseSicQuery("sic"), null);
    assert.equal(parseSicQuery(""), null);
    assert.equal(parseSicQuery(null), null);
  });
});
