import assert from "node:assert/strict";
import path from "node:path";
import { describe, it } from "node:test";
import { ESLint } from "eslint";
import {
  EFFECT_AND_TIMER_ALLOWLIST,
  OG_IMAGE_ALLOWLIST,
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

  it("forbids raw Tailwind palette classes and hex literals across all non-OG app/*.tsx files", async () => {
    const samplePaths = [
      "app/page.tsx",
      "app/layout.tsx",
      "app/design/page.tsx",
      "app/components/button.tsx",
      "app/any-new-route/page.tsx",
    ];
    for (const relPath of samplePaths) {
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
  });

  it("forbids off-scale spacing classes and arbitrary px values in non-OG app/*.tsx files", async () => {
    for (const bad of ["p-3.5", "py-3.5", "gap-5", "space-y-5", "space-y-0.5", "px-[10px]", "w-[42px]", "-top-[10px]"]) {
      const hits = await lintSnippet(
        "app/any-new-route/page.tsx",
        `export const cls = "${bad}";\n`,
      );
      assert.ok(
        hits.some((m) => m.ruleId === "haystack/no-off-scale-spacing"),
        `expected ${bad} to fail haystack/no-off-scale-spacing`,
      );
    }

    const okHits = await lintSnippet(
      "app/any-new-route/page.tsx",
      'export const okCls = "p-4 md:p-6 gap-2 space-y-8 py-0 px-gutter-sm sm:px-gutter-md min-w-[36rem]";\n',
    );
    assert.equal(
      okHits.filter((m) => m.ruleId === "haystack/no-off-scale-spacing").length,
      0,
      "permitted 4px-grid steps and rem table widths should pass",
    );
  });

  it("exempts only app/[ticker]/opengraph-image.tsx from token and spacing rules", async () => {
    assert.deepEqual(OG_IMAGE_ALLOWLIST, ["app/[ticker]/opengraph-image.tsx"]);
    const messages = await lintSnippet(
      "app/[ticker]/opengraph-image.tsx",
      'export const og = "text-zinc-300 bg-[#09090b] p-3.5 gap-[12px]";\n',
    );
    assert.equal(
      messages.filter(
        (m) =>
          m.ruleId === "haystack/no-raw-color-classes" ||
          m.ruleId === "haystack/no-off-scale-spacing",
      ).length,
      0,
      "app/[ticker]/opengraph-image.tsx must stay exempt",
    );
  });
});
