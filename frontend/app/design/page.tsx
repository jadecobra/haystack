import type { Metadata } from "next";
import { Card, PageShell, TextLink } from "../components";

export const metadata: Metadata = {
  title: "Design System - LongMuch",
  description: "Internal token, typography, spacing, border, and focus workbench.",
  robots: { index: false, follow: false },
};

const COLOR_GROUPS = [
  {
    heading: "Surfaces",
    items: [
      {
        name: "--lm-canvas",
        utility: "bg-canvas",
        role: "Root page background",
        contrast: "Base",
        swatchClass: "bg-canvas",
      },
      {
        name: "--lm-surface",
        utility: "bg-surface",
        role: "Cards, inputs, alternating rows",
        contrast: "Elevated layer",
        swatchClass: "bg-surface",
      },
      {
        name: "--lm-surface-muted",
        utility: "bg-surface-muted",
        role: "Quiet elevated panels",
        contrast: "60% surface alpha",
        swatchClass: "bg-surface-muted",
      },
      {
        name: "--lm-surface-hover",
        utility: "bg-surface-hover",
        role: "Control hover state",
        contrast: "Interactive hover",
        swatchClass: "bg-surface-hover",
      },
      {
        name: "--lm-surface-active",
        utility: "bg-surface-active",
        role: "Pressed or selected surface",
        contrast: "Interactive active",
        swatchClass: "bg-surface-active",
      },
      {
        name: "--lm-surface-stripe",
        utility: "bg-surface-stripe",
        role: "Table column tint",
        contrast: "4% muted alpha",
        swatchClass: "bg-surface-stripe",
      },
    ],
  },
  {
    heading: "Text hierarchy",
    items: [
      {
        name: "--lm-foreground",
        utility: "text-foreground",
        role: "Primary ink (legacy alias)",
        contrast: "19.06:1 on canvas",
        swatchClass: "bg-foreground",
      },
      {
        name: "--lm-text-strong",
        utility: "text-strong",
        role: "Headings and key values",
        contrast: "19.06:1 on canvas",
        swatchClass: "bg-strong",
      },
      {
        name: "--lm-text-body",
        utility: "text-body",
        role: "Body copy and table cells",
        contrast: "13.46:1 on canvas",
        swatchClass: "bg-body",
      },
      {
        name: "--lm-formula",
        utility: "text-formula",
        role: "Monospace equations",
        contrast: "15.68:1 on canvas",
        swatchClass: "bg-formula",
      },
      {
        name: "--lm-muted",
        utility: "text-muted",
        role: "Secondary prose and headers",
        contrast: "7.76:1 on canvas",
        swatchClass: "bg-muted",
      },
      {
        name: "--lm-muted-2",
        utility: "text-muted-2",
        role: "Subtle notes (legacy alias)",
        contrast: "5.89:1 on canvas",
        swatchClass: "bg-muted-2",
      },
      {
        name: "--lm-text-subtle",
        utility: "text-subtle",
        role: "Placeholders and caveats",
        contrast: "5.89:1 on canvas",
        swatchClass: "bg-subtle",
      },
    ],
  },
  {
    heading: "Accents, status, borders, and focus",
    items: [
      {
        name: "--lm-accent",
        utility: "bg-accent",
        role: "Primary CTA fill",
        contrast: "19.06:1 vs accent-fg",
        swatchClass: "bg-accent",
      },
      {
        name: "--lm-accent-hover",
        utility: "bg-accent-hover",
        role: "Primary CTA hover fill",
        contrast: "15.68:1 vs accent-fg",
        swatchClass: "bg-accent-hover",
      },
      {
        name: "--lm-accent-fg",
        utility: "text-accent-fg",
        role: "Ink on accent fill",
        contrast: "19.06:1 on accent",
        swatchClass: "bg-accent-fg",
      },
      {
        name: "--lm-danger",
        utility: "text-danger",
        role: "Validation errors and alerts",
        contrast: "7.19:1 on canvas",
        swatchClass: "bg-danger",
      },
      {
        name: "--lm-edge",
        utility: "border-edge",
        role: "Structural card hairline",
        contrast: "1.34:1 on canvas",
        swatchClass: "bg-edge",
      },
      {
        name: "--lm-edge-strong",
        utility: "border-edge-strong",
        role: "Emphasized divider",
        contrast: "1.91:1 on canvas",
        swatchClass: "bg-edge-strong",
      },
      {
        name: "--lm-edge-control",
        utility: "border-edge-control",
        role: "Interactive control boundary",
        contrast: "3.67:1 on surface",
        swatchClass: "bg-edge-control",
      },
      {
        name: "--lm-edge-focus",
        utility: "outline-edge-focus",
        role: "Keyboard focus ring",
        contrast: "19.06:1 on canvas",
        swatchClass: "bg-edge-focus",
      },
      {
        name: "--lm-table-border",
        utility: "border-table-border",
        role: "Table header and row line",
        contrast: "1.34:1 on canvas",
        swatchClass: "bg-table-border",
      },
      {
        name: "--lm-table-border-subtle",
        utility: "border-table-border-subtle",
        role: "Table column hairline",
        contrast: "40% edge alpha",
        swatchClass: "bg-table-border-subtle",
      },
      {
        name: "--lm-table-border-group",
        utility: "border-table-border-group",
        role: "Table group divider",
        contrast: "2.57:1 on canvas",
        swatchClass: "bg-table-border-group",
      },
    ],
  },
] as const;

const TYPE_ROLES = [
  {
    role: "Display or page title",
    token: "text-role-display",
    meta: "clamp(30px..48px) / lh 1.1 / 700 / -0.03em",
    sample: "LongMuch Financial Metrics",
    className: "text-role-display text-strong",
  },
  {
    role: "Section heading",
    token: "text-role-section",
    meta: "clamp(20px..24px) / lh 1.25 / 600 / -0.02em",
    sample: "Owner earnings and valuation",
    className: "text-role-section text-strong",
  },
  {
    role: "Card title",
    token: "text-role-card",
    meta: "18px / lh 1.35 / 600 / -0.01em",
    sample: "Price is what I pay",
    className: "text-role-card text-strong",
  },
  {
    role: "Body",
    token: "text-role-body",
    meta: "16px / lh 1.5 / 400 / 0em",
    sample:
      "Annual SEC 10-K metrics computed directly from company filings with no login or database.",
    className: "text-role-body text-body",
  },
  {
    role: "Secondary or caption",
    token: "text-role-caption",
    meta: "14px / lh 1.4 / 400 / 0em",
    sample: "All figures in USD millions unless noted per share.",
    className: "text-role-caption text-muted",
  },
  {
    role: "Numeric (tabular-nums)",
    token: "text-role-numeric tabular-nums font-mono",
    meta: "15px / lh 1.4 / 500 / 0em",
    sample: "$341.43   2.11%   47.3 yrs   +14.8%",
    className: "text-role-numeric tabular-nums font-mono text-strong",
  },
  {
    role: "Mono formula",
    token: "text-role-formula font-mono text-formula",
    meta: "14px / lh 1.5 / 400 / 0em",
    sample: "Owner Earnings = Operating Cash Flow - Maintenance CapEx",
    className: "text-role-formula font-mono text-formula",
  },
] as const;

const SPACING_SCALE = [
  { token: "--lm-space-1", step: "1", px: "4px", cssVar: "var(--lm-space-1)", use: "Tight inline gap" },
  { token: "--lm-space-2", step: "2", px: "8px", cssVar: "var(--lm-space-2)", use: "Control group, cell padding" },
  { token: "--lm-space-3", step: "3", px: "12px", cssVar: "var(--lm-space-3)", use: "Field gap, compact stack" },
  { token: "--lm-space-4", step: "4", px: "16px", cssVar: "var(--lm-space-4)", use: "Mobile gutter, card padding" },
  { token: "--lm-space-6", step: "6", px: "24px", cssVar: "var(--lm-space-6)", use: "Desktop gutter, section gap" },
  { token: "--lm-space-8", step: "8", px: "32px", cssVar: "var(--lm-space-8)", use: "Subsection rhythm" },
  { token: "--lm-space-12", step: "12", px: "48px", cssVar: "var(--lm-space-12)", use: "Major section break" },
  { token: "--lm-space-16", step: "16", px: "64px", cssVar: "var(--lm-space-16)", use: "Page vertical padding" },
] as const;

const RADII = [
  {
    token: "--lm-radius-card",
    utility: "rounded-card",
    value: "0.5rem (8px)",
    className: "rounded-card",
  },
  {
    token: "--lm-radius-control-md",
    utility: "rounded-control-md",
    value: "0.5rem (8px)",
    className: "rounded-control-md",
  },
  {
    token: "--lm-radius-control",
    utility: "rounded-control",
    value: "1rem (16px)",
    className: "rounded-control",
  },
  {
    token: "--lm-radius-control-sm",
    utility: "rounded-control-sm",
    value: "1.5rem (24px)",
    className: "rounded-control-sm",
  },
  {
    token: "--lm-radius-pill",
    utility: "rounded-pill",
    value: "9999px",
    className: "rounded-pill",
  },
] as const;

const BORDERS = [
  {
    token: "--lm-edge",
    utility: "border-edge",
    role: "Card and section hairline",
    className: "border border-edge",
  },
  {
    token: "--lm-edge-strong",
    utility: "border-edge-strong",
    role: "Emphasized structural divider",
    className: "border border-edge-strong",
  },
  {
    token: "--lm-edge-control",
    utility: "border-edge-control",
    role: "Interactive input and button edge",
    className: "border border-edge-control",
  },
  {
    token: "--lm-table-border",
    utility: "border-table-border",
    role: "Table header and row border",
    className: "border border-table-border",
  },
  {
    token: "--lm-table-border-subtle",
    utility: "border-table-border-subtle",
    role: "Table column hairline",
    className: "border border-table-border-subtle",
  },
  {
    token: "--lm-table-border-group",
    utility: "border-t-2 border-table-border-group",
    role: "Table group top divider",
    className: "border border-edge border-t-2 border-t-table-border-group",
  },
] as const;

const SECTION_LINKS = [
  { href: "#colors", label: "Colors" },
  { href: "#typography", label: "Typography" },
  { href: "#spacing", label: "Spacing" },
  { href: "#radii-borders", label: "Radii & borders" },
  { href: "#focus-motion", label: "Focus & targets" },
] as const;

export default function DesignPage() {
  return (
    <PageShell maxWidth="wide" textAlign="start">
      <div className="space-y-12">
        <header className="space-y-4">
          <p className="text-role-caption text-subtle">
            <TextLink href="/" className="lm-focus-ring rounded-control-md">
              Back to LongMuch
            </TextLink>
          </p>
          <h1 className="text-role-display text-strong">Design system</h1>
          <p className="max-w-reading text-role-body text-muted">
            Internal workbench for LongMuch HIG tokens, strict 4px spacing, semantic typography,
            borders, and accessibility focus states.
          </p>
          <nav aria-label="Design system sections" className="pt-2">
            <ul className="flex flex-wrap gap-2">
              {SECTION_LINKS.map((item) => (
                <li key={item.href}>
                  <a
                    href={item.href}
                    className="inline-flex min-h-11 items-center rounded-control-md border border-edge-control bg-surface px-4 py-2 text-role-caption text-body hover:bg-surface-hover hover:text-strong lm-focus-ring"
                  >
                    {item.label}
                  </a>
                </li>
              ))}
            </ul>
          </nav>
        </header>

        <section id="colors" className="space-y-6 scroll-mt-8">
          <div className="space-y-2">
            <h2 className="text-role-section text-strong">Color and surface tokens</h2>
            <p className="text-role-caption text-muted">
              Dark mode default (<code className="font-mono text-body">color-scheme: dark</code>).
              All body text tokens exceed 4.5:1 against canvas and surface.
            </p>
          </div>
          {COLOR_GROUPS.map((group) => (
            <div key={group.heading} className="space-y-3">
              <h3 className="text-role-card text-strong">{group.heading}</h3>
              <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
                {group.items.map((item) => (
                  <div
                    key={item.name}
                    className="flex items-start gap-4 rounded-card border border-edge bg-surface p-4"
                  >
                    <div
                      aria-hidden="true"
                      className={`h-12 w-12 shrink-0 rounded-control-md border border-edge-control ${item.swatchClass}`}
                    />
                    <div className="min-w-0 space-y-1">
                      <p className="font-mono text-role-caption text-strong break-words">
                        {item.name}
                      </p>
                      <p className="font-mono text-role-caption text-muted break-words">
                        {item.utility}
                      </p>
                      <p className="text-role-caption text-body">{item.role}</p>
                      <p className="text-role-caption text-subtle">{item.contrast}</p>
                    </div>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </section>

        <section id="typography" className="space-y-6 scroll-mt-8">
          <div className="space-y-2">
            <h2 className="text-role-section text-strong">Typography scale</h2>
            <p className="text-role-caption text-muted">
              Seven semantic roles using Geist Sans and Geist Mono with fixed line heights and
              tracking.
            </p>
          </div>
          <div className="space-y-4">
            {TYPE_ROLES.map((item) => (
              <Card key={item.role} variant="raised" className="bg-surface p-4 sm:p-6">
                <div className="space-y-2">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <h3 className="text-role-card text-strong">{item.role}</h3>
                    <span className="font-mono text-role-caption text-subtle">{item.meta}</span>
                  </div>
                  <p className="font-mono text-role-caption text-muted">{item.token}</p>
                  <p className={`pt-2 break-words ${item.className}`}>{item.sample}</p>
                </div>
              </Card>
            ))}
          </div>
        </section>

        <section id="spacing" className="space-y-6 scroll-mt-8">
          <div className="space-y-2">
            <h2 className="text-role-section text-strong">Spacing scale and grid</h2>
            <p className="text-role-caption text-muted">
              Strict 4px grid with eight steps (4, 8, 12, 16, 24, 32, 48, 64px). Off-scale values
              are forbidden.
            </p>
          </div>

          <Card variant="raised" className="bg-surface p-4 sm:p-6">
            <div className="space-y-4">
              {SPACING_SCALE.map((item) => (
                <div
                  key={item.token}
                  className="grid grid-cols-1 gap-2 border-b border-table-border-subtle pb-3 last:border-b-0 last:pb-0 md:grid-cols-12 md:items-center md:gap-4"
                >
                  <div className="md:col-span-4">
                    <p className="font-mono text-role-caption text-strong">
                      {item.token} ({item.px})
                    </p>
                    <p className="text-role-caption text-subtle">
                      Step {item.step} · {item.use}
                    </p>
                  </div>
                  <div className="md:col-span-8 flex items-center min-w-0">
                    <div
                      aria-hidden="true"
                      className="h-3 max-w-full bg-accent"
                      style={{ width: item.cssVar }}
                    />
                  </div>
                </div>
              ))}
            </div>
          </Card>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
            <Card variant="raised" className="bg-surface p-4 space-y-1">
              <h3 className="text-role-card text-strong">Breakpoints</h3>
              <p className="font-mono text-role-caption text-body">390px, 768px, 1024px, 1440px</p>
              <p className="text-role-caption text-subtle">Mobile-first with zero overflow</p>
            </Card>
            <Card variant="raised" className="bg-surface p-4 space-y-1">
              <h3 className="text-role-card text-strong">Container max-width</h3>
              <p className="font-mono text-role-caption text-body">
                --lm-container-max (80rem / 1280px)
              </p>
              <p className="text-role-caption text-subtle">
                Prose: --lm-container-prose (48rem / 768px)
              </p>
            </Card>
            <Card variant="raised" className="bg-surface p-4 space-y-1">
              <h3 className="text-role-card text-strong">Horizontal gutters</h3>
              <p className="font-mono text-role-caption text-body">
                --lm-gutter-sm (16px) / --lm-gutter-md (24px)
              </p>
              <p className="text-role-caption text-subtle">px-gutter-sm sm:px-gutter-md</p>
            </Card>
          </div>
        </section>

        <section id="radii-borders" className="space-y-6 scroll-mt-8">
          <div className="space-y-2">
            <h2 className="text-role-section text-strong">Radii and borders</h2>
            <p className="text-role-caption text-muted">
              Corner tokens and border hierarchy for cards, controls, and financial tables.
            </p>
          </div>

          <div className="space-y-3">
            <h3 className="text-role-card text-strong">Corner radii</h3>
            <div className="grid grid-cols-1 gap-4 md:grid-cols-3 lg:grid-cols-5">
              {RADII.map((item) => (
                <div
                  key={item.token}
                  className="space-y-3 rounded-card border border-edge bg-surface p-4"
                >
                  <div
                    aria-hidden="true"
                    className={`h-16 w-full border border-edge-control bg-canvas ${item.className}`}
                  />
                  <div className="space-y-1">
                    <p className="font-mono text-role-caption text-strong break-words">
                      {item.token}
                    </p>
                    <p className="font-mono text-role-caption text-muted">{item.utility}</p>
                    <p className="text-role-caption text-subtle">{item.value}</p>
                  </div>
                </div>
              ))}
            </div>
          </div>

          <div className="space-y-3">
            <h3 className="text-role-card text-strong">Borders</h3>
            <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3">
              {BORDERS.map((item) => (
                <div
                  key={item.token}
                  className={`space-y-1 rounded-card bg-surface p-4 ${item.className}`}
                >
                  <p className="font-mono text-role-caption text-strong break-words">
                    {item.token}
                  </p>
                  <p className="font-mono text-role-caption text-muted break-words">
                    {item.utility}
                  </p>
                  <p className="text-role-caption text-subtle">{item.role}</p>
                </div>
              ))}
            </div>
          </div>

          <div className="space-y-3">
            <h3 className="text-role-card text-strong">Table border and stripe specimen</h3>
            <div className="overflow-x-auto rounded-card border border-table-border bg-surface p-4">
              <table className="w-full border-separate border-spacing-0 text-role-caption">
                <thead>
                  <tr>
                    <th
                      scope="col"
                      className="border-b border-table-border py-2 px-2 text-left font-semibold text-muted"
                    >
                      Metric
                    </th>
                    <th
                      scope="col"
                      className="border-b border-l border-table-border-subtle py-2 px-2 text-left font-semibold text-muted"
                    >
                      FY 2025
                    </th>
                    <th
                      scope="col"
                      className="border-b border-l border-table-border-subtle py-2 px-2 text-left font-semibold text-muted"
                    >
                      FY 2024
                    </th>
                  </tr>
                </thead>
                <tbody>
                  <tr>
                    <th
                      colSpan={3}
                      scope="colgroup"
                      className="border-t-2 border-table-border-group bg-surface py-3 px-2 text-left font-semibold text-strong"
                    >
                      Owner Earnings
                    </th>
                  </tr>
                  <tr className="bg-canvas">
                    <td className="py-2 px-2 text-body">Operating cash flow</td>
                    <td className="border-l border-table-border-subtle bg-surface-stripe py-2 px-2 font-mono tabular-nums text-strong">
                      $118,254
                    </td>
                    <td className="border-l border-table-border-subtle py-2 px-2 font-mono tabular-nums text-body">
                      $110,543
                    </td>
                  </tr>
                  <tr className="bg-surface">
                    <td className="py-2 px-2 text-body">Maintenance CapEx</td>
                    <td className="border-l border-table-border-subtle bg-surface-stripe py-2 px-2 font-mono tabular-nums text-strong">
                      $9,447
                    </td>
                    <td className="border-l border-table-border-subtle py-2 px-2 font-mono tabular-nums text-body">
                      $10,959
                    </td>
                  </tr>
                </tbody>
              </table>
            </div>
          </div>
        </section>

        <section id="focus-motion" className="space-y-6 scroll-mt-8">
          <div className="space-y-2">
            <h2 className="text-role-section text-strong">Focus styles, targets, and motion</h2>
            <p className="text-role-caption text-muted">
              Tab through the live controls below to inspect{" "}
              <code className="font-mono text-body">:focus-visible</code> contrast and target
              sizing.
            </p>
          </div>

          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <Card variant="raised" className="bg-surface p-4 sm:p-6 space-y-4">
              <h3 className="text-role-card text-strong">Interactive targets and focus</h3>
              <div className="flex flex-wrap items-center gap-3">
                <button
                  type="button"
                  className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-control-md bg-accent px-4 py-2 text-role-body font-semibold text-accent-fg hover:bg-accent-hover lm-focus-ring"
                >
                  Primary 44px
                </button>
                <button
                  type="button"
                  className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-control-md border border-edge-control bg-surface px-4 py-2 text-role-body font-medium text-strong hover:bg-surface-hover active:bg-surface-active lm-focus-ring"
                >
                  Secondary 44px
                </button>
                <button
                  type="button"
                  className="inline-flex min-h-6 min-w-6 items-center justify-center rounded-control-md border border-edge-control bg-surface px-2 text-role-caption text-body hover:bg-surface-hover hover:text-strong lm-focus-ring"
                >
                  Inline 24px
                </button>
              </div>
              <div className="space-y-2">
                <label htmlFor="design-input-specimen" className="block text-role-caption text-body">
                  Labeled control (<code className="font-mono text-strong">--lm-edge-control</code>{" "}
                  border)
                </label>
                <input
                  id="design-input-specimen"
                  type="text"
                  placeholder="enter stock ticker e.g. AAPL"
                  className="min-h-11 w-full rounded-control-md border border-edge-control bg-canvas px-4 py-2 text-role-body text-strong placeholder:text-subtle lm-focus-ring"
                />
              </div>
            </Card>

            <Card variant="raised" className="bg-surface p-4 sm:p-6 space-y-4">
              <h3 className="text-role-card text-strong">Focus ring and reduced motion spec</h3>
              <div className="flex flex-wrap items-center gap-4">
                <span className="inline-flex min-h-11 min-w-11 items-center justify-center rounded-control-md border border-edge-control bg-canvas px-4 py-2 text-role-caption text-strong outline-2 outline-offset-2 outline-edge-focus">
                  Visible focus ring (2px, offset 2px)
                </span>
              </div>
              <dl className="space-y-2 text-role-caption">
                <div>
                  <dt className="text-muted">Ring tokens</dt>
                  <dd className="font-mono text-body">
                    --lm-edge-focus / --lm-focus-ring-width / --lm-focus-ring-offset
                  </dd>
                </div>
                <div>
                  <dt className="text-muted">Reduced motion</dt>
                  <dd className="text-body">
                    <code className="font-mono text-strong">prefers-reduced-motion: reduce</code>{" "}
                    disables <code className="font-mono text-strong">.lm-spinner</code>,{" "}
                    <code className="font-mono text-strong">.lm-skeleton-bar</code>, and{" "}
                    <code className="font-mono text-strong">.lm-cell-reveal</code> animations.
                  </dd>
                </div>
              </dl>
            </Card>
          </div>
        </section>
      </div>
    </PageShell>
  );
}
