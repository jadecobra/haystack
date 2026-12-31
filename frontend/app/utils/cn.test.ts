import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { cn } from "./cn.ts";

describe("cn custom tailwind-merge groups", () => {
  it("preserves both text-role-* font-size tokens and semantic text color tokens", () => {
    assert.equal(
      cn("text-accent-fg", "text-role-body"),
      "text-accent-fg text-role-body",
    );
    assert.equal(
      cn("text-role-caption text-danger"),
      "text-role-caption text-danger",
    );
  });

  it("still overrides conflicting color tokens", () => {
    assert.equal(
      cn("text-role-body text-muted", "text-strong"),
      "text-role-body text-strong",
    );
  });

  it("overrides conflicting text-role-* font-size tokens", () => {
    assert.equal(
      cn("text-role-body", "text-role-card"),
      "text-role-card",
    );
  });
});
