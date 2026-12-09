import assert from "node:assert/strict";
import { describe, it } from "node:test";
import { backendOrigin, DEFAULT_BACKEND_ORIGIN } from "./backendOrigin.ts";

describe("backendOrigin (#163)", () => {
  it("prefers BACKEND_ORIGIN over the legacy name", () => {
    assert.equal(
      backendOrigin({ BACKEND_ORIGIN: "https://api.example", HAYSTACK_BACKEND_ORIGIN: "https://old.example" }),
      "https://api.example",
    );
  });

  it("falls back to HAYSTACK_BACKEND_ORIGIN when BACKEND_ORIGIN is unset or empty", () => {
    assert.equal(backendOrigin({ HAYSTACK_BACKEND_ORIGIN: "https://old.example" }), "https://old.example");
    assert.equal(
      backendOrigin({ BACKEND_ORIGIN: "", HAYSTACK_BACKEND_ORIGIN: "https://old.example" }),
      "https://old.example",
    );
  });

  it("uses the local FastAPI port when neither is set", () => {
    assert.equal(backendOrigin({}), DEFAULT_BACKEND_ORIGIN);
    assert.equal(DEFAULT_BACKEND_ORIGIN, "http://127.0.0.1:8000");
  });
});
