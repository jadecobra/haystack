import assert from "node:assert/strict";
import path from "node:path";
import { describe, it } from "node:test";
import { ESLint } from "eslint";
import { EFFECT_AND_TIMER_ALLOWLIST } from "./eslint.config.mjs";

const FRONTEND_DIR = import.meta.dirname;
const REPO_ROOT = path.dirname(FRONTEND_DIR);

function createLinter(cwd = FRONTEND_DIR) {
  return new ESLint({
    cwd,
    overrideConfigFile: path.join(FRONTEND_DIR, "eslint.config.mjs"),
  });
}

async function lintSnippet(relPath, code, cwd) {
  const eslint = createLinter(cwd);
  const [result] = await eslint.lintText(code, {
    filePath: path.join(FRONTEND_DIR, relPath),
  });
  return result.messages;
}

describe("frontend eslint boundaries (#168)", () => {
  it("forbids react imports inside lib/", async () => {
    const messages = await lintSnippet(
      "lib/fake.ts",
      'import { useState } from "react";\nexport const x = useState;\n',
    );
    assert.ok(
      messages.some((m) => m.ruleId === "no-restricted-imports"),
      `expected no-restricted-imports, got: ${JSON.stringify(messages)}`,
    );
  });

  it("forbids next/* imports inside lib/", async () => {
    const messages = await lintSnippet(
      "lib/fake.ts",
      'import Link from "next/link";\nexport const L = Link;\n',
    );
    assert.ok(
      messages.some((m) => m.ruleId === "no-restricted-imports"),
      `expected no-restricted-imports, got: ${JSON.stringify(messages)}`,
    );
  });

  it("forbids unallowlisted useEffect, setTimeout, and setInterval calls", async () => {
    const messages = await lintSnippet(
      "app/unapproved.tsx",
      [
        'import { useEffect } from "react";',
        "export function Demo() {",
        "  useEffect(() => {}, []);",
        "  setTimeout(() => {}, 10);",
        "  window.setInterval(() => {}, 10);",
        "  return null;",
        "}",
      ].join("\n"),
    );
    const hits = messages.filter(
      (m) => m.ruleId === "haystack/no-unapproved-effects-or-timers",
    );
    assert.equal(hits.length, 3);
  });

  it("allows calls within cap and rejects calls exceeding cap in allowlisted files", async () => {
    const messages = await lintSnippet(
      "app/components/google-analytics.tsx",
      [
        'import { useEffect } from "react";',
        "export function GoogleAnalytics() {",
        "  useEffect(() => {}, []);",
        "  useEffect(() => {}, []);",
        "  return null;",
        "}",
      ].join("\n"),
    );
    const hits = messages.filter(
      (m) => m.ruleId === "haystack/no-unapproved-effects-or-timers",
    );
    assert.equal(hits.length, 1);
    assert.match(hits[0].message, /exceeds allowlist cap \(1\)/);
  });

  it("resolves allowlist paths from the config directory when ESLint runs from the repo root (#179)", async () => {
    const messages = await lintSnippet(
      "app/components/google-analytics.tsx",
      [
        'import { useEffect } from "react";',
        "export function GoogleAnalytics() {",
        "  useEffect(() => {}, []);",
        "  return null;",
        "}",
      ].join("\n"),
      REPO_ROOT,
    );
    const hits = messages.filter(
      (m) => m.ruleId === "haystack/no-unapproved-effects-or-timers",
    );
    assert.deepEqual(hits, []);
  });

  it("forbids setInterval in allowlist and in removed elapsed hook (#176)", async () => {
    for (const [file, budget] of Object.entries(EFFECT_AND_TIMER_ALLOWLIST)) {
      assert.equal(budget.setInterval, 0, `${file} should have setInterval === 0`);
    }
    const messages = await lintSnippet(
      "app/hooks/use-elapsed-ms.ts",
      "window.setInterval(() => {}, 100);\n",
    );
    assert.ok(
      messages.some(
        (m) => m.ruleId === "haystack/no-unapproved-effects-or-timers",
      ),
      `expected haystack/no-unapproved-effects-or-timers, got: ${JSON.stringify(messages)}`,
    );
  });
});
