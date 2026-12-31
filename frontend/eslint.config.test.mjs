import assert from "node:assert/strict";
import path from "node:path";
import { describe, it } from "node:test";
import { ESLint } from "eslint";
import {
  EFFECT_AND_TIMER_ALLOWLIST,
  MIGRATED_PRIMITIVE_FILES,
} from "./eslint.config.mjs";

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

  it("enforces zero useEffect budget in google-analytics.tsx after #345", async () => {
    const messages = await lintSnippet(
      "app/components/google-analytics.tsx",
      [
        'import { useEffect } from "react";',
        "export function GoogleAnalytics() {",
        "  useEffect(() => {}, []);",
        "  return null;",
        "}",
      ].join("\n"),
    );
    const hits = messages.filter(
      (m) => m.ruleId === "haystack/no-unapproved-effects-or-timers",
    );
    assert.equal(hits.length, 1);
    assert.match(hits[0].message, /useEffect is not allowlisted/);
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
    assert.equal(hits.length, 1);
    assert.match(hits[0].message, /app\/components\/google-analytics\.tsx/);
  });

  it("forbids useEffect, setTimeout, and setInterval across the allowlist", async () => {
    for (const [file, budget] of Object.entries(EFFECT_AND_TIMER_ALLOWLIST)) {
      assert.equal(budget.useEffect, 0, `${file} should have useEffect === 0`);
      assert.equal(budget.setTimeout, 0, `${file} should have setTimeout === 0`);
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

  it("forbids raw Tailwind palette classes and hex literals in migrated primitives", async () => {
    for (const relPath of MIGRATED_PRIMITIVE_FILES) {
      const paletteHits = await lintSnippet(
        relPath,
        'export const cls = "text-zinc-300 hover:bg-red-500 border-emerald-400/50 hover:text-white";\n',
      );
      assert.ok(
        paletteHits.some((m) => m.ruleId === "haystack/no-raw-color-classes"),
        `${relPath} should reject raw palette classes`,
      );

      const importantHits = await lintSnippet(
        relPath,
        'export const impCls = "!text-zinc-300 hover:bg-red-500!";\n',
      );
      assert.ok(
        importantHits.some((m) => m.ruleId === "haystack/no-raw-color-classes"),
        `${relPath} should reject raw palette classes with important modifiers`,
      );

      const hexHits = await lintSnippet(
        relPath,
        'export const hexCls = "bg-[#fafafa] border-[#27272a]";\n',
      );
      assert.ok(
        hexHits.some((m) => m.ruleId === "haystack/no-raw-color-classes"),
        `${relPath} should reject raw hex literals`,
      );

      const semanticHits = await lintSnippet(
        relPath,
        'export const okCls = "bg-accent text-accent-fg hover:bg-accent-hover border-edge-control lm-focus-ring";\n',
      );
      assert.equal(
        semanticHits.filter((m) => m.ruleId === "haystack/no-raw-color-classes")
          .length,
        0,
        `${relPath} should allow semantic tokens`,
      );
    }

    for (const expected of [
      "app/components/table.tsx",
      "app/components/data-table.tsx",
      "app/screen/screen-view.tsx",
      "app/sectors/page.tsx",
      "app/sector/[slug]/page.tsx",
      "app/sector-table.tsx",
      "app/backtest/page.tsx",
      "app/backtest/backtest-view.tsx",
    ]) {
      assert.ok(
        MIGRATED_PRIMITIVE_FILES.includes(expected),
        `${expected} must be covered by MIGRATED_PRIMITIVE_FILES`,
      );
    }
  });

  it("includes shell, newsletter, analyze, and docs in raw-palette enforcement (#490)", () => {
    for (const relPath of [
      "app/components/page-shell.tsx",
      "app/components/newsletter-signup.tsx",
      "app/analyze-page.tsx",
      "app/docs/page.tsx",
    ]) {
      assert.ok(
        MIGRATED_PRIMITIVE_FILES.includes(relPath),
        `${relPath} must be covered by MIGRATED_PRIMITIVE_FILES`,
      );
    }
  });

  it("includes TickerReport and /[ticker] in raw-palette enforcement (#492)", () => {
    for (const relPath of [
      "app/components/ticker-report.tsx",
      "app/[ticker]/page.tsx",
    ]) {
      assert.ok(
        MIGRATED_PRIMITIVE_FILES.includes(relPath),
        `${relPath} must be covered by MIGRATED_PRIMITIVE_FILES`,
      );
    }
  });

  it("does not enforce raw color rule on unmigrated pages or OG image", async () => {
    for (const relPath of [
      "app/[ticker]/opengraph-image.tsx",
      "app/layout.tsx",
    ]) {
      const messages = await lintSnippet(
        relPath,
        'export const legacy = "text-zinc-300 bg-[#09090b]";\n',
      );
      assert.equal(
        messages.filter((m) => m.ruleId === "haystack/no-raw-color-classes")
          .length,
        0,
        `${relPath} should remain out of scope for now`,
      );
    }
  });
});
