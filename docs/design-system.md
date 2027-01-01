# LongMuch Design System

This specification defines the visual tokens, layout rules, typography roles, and accessibility requirements for `frontend/app/`. Inspect live tokens at `/design` when running the local frontend.

## Base principles

LongMuch follows the Apple Human Interface Guidelines (HIG) priorities of clarity, deference, and depth, with usability and accessibility as hard requirements.

- **Clarity.** Text stays legible at every viewport width, numbers align in columns, and interactive controls look clickable without guessing.
- **Deference.** Chrome stays quiet (`--lm-canvas`, `--lm-surface`, hairline `--lm-edge`) so SEC 10-K metrics, ratios, and formulas hold visual attention.
- **Depth.** Distinct surface layers (`canvas` < `surface` < `surface-hover` < `surface-active`) and borders separate groups, table headers, and active controls without drop shadows.

## Spacing scale

Use a single 4px grid with eight permitted steps. Do not mix off-scale classes such as `p-3.5`, `py-5`, `gap-5`, `space-y-0.5`, or arbitrary `[...px]` values in `frontend/app/`. ESLint enforces this rule (`haystack/no-off-scale-spacing`) across `frontend/app/**/*.tsx`, with `frontend/app/[ticker]/opengraph-image.tsx` exempt.

| Token | Tailwind step | Value | Common use |
|---|---|---|---|
| `--lm-space-1` | `1` | `0.25rem` (`4px`) | Tight inline gaps, badge spacing |
| `--lm-space-2` | `2` | `0.5rem` (`8px`) | Control groups, table cell padding |
| `--lm-space-3` | `3` | `0.75rem` (`12px`) | Form field gaps, compact card stacks |
| `--lm-space-4` | `4` | `1rem` (`16px`) | Mobile page gutter, card padding, block gaps |
| `--lm-space-6` | `6` | `1.5rem` (`24px`) | Desktop page gutter, card padding, section gaps |
| `--lm-space-8` | `8` | `2rem` (`32px`) | Subsection rhythm, footer padding |
| `--lm-space-12` | `12` | `3rem` (`48px`) | Major section breaks |
| `--lm-space-16` | `16` | `4rem` (`64px`) | Top-level page vertical padding on desktop |

## Grid and responsive rules

Design mobile-first and verify zero horizontal overflow across all four target widths.

- **Breakpoints.** `390px` (mobile base), `768px` (`md`), `1024px` (`lg`), and `1440px` (wide desktop). Use Tailwind `sm:` (`640px`) only when stepping existing shell gutters between mobile and tablet.
- **Container max-width.** Use one primary container width token: `--lm-container-max` (`80rem` or `1280px`, Tailwind `max-w-page`). Narrow reading views such as `/docs` use `--lm-container-prose` (`48rem` or `768px`, Tailwind `max-w-reading`).
- **Horizontal gutters.** Use `--lm-gutter-sm` (`1rem` or `16px`, Tailwind `px-gutter-sm`) at `390px` and `--lm-gutter-md` (`1.5rem` or `24px`, Tailwind `sm:px-gutter-md`) at `640px` (`sm:`) and above.
- **Tables.** Wide data tables scroll inside their own `overflow-x-auto` wrapper so the document viewport never scrolls horizontally.

## Typography scale

All roles map to `--text-role-*` tokens in `frontend/app/globals.css`. Sans roles use `--font-sans` (Geist Sans) and numeric or formula roles use `--font-mono` (Geist Mono).

| Role | Token | Size | Line height | Weight | Tracking | Notes |
|---|---|---|---|---|---|---|
| Display or page title | `text-role-display` | `clamp(1.875rem, 1.35rem + 2.2vw, 3rem)` (`30px` to `48px`) | `1.1` | `700` | `-0.03em` | One `h1` per page |
| Section heading | `text-role-section` | `clamp(1.25rem, 1.1rem + 0.6vw, 1.5rem)` (`20px` to `24px`) | `1.25` | `600` | `-0.02em` | Major `h2` regions |
| Card title | `text-role-card` | `1.125rem` (`18px`) | `1.35` | `600` | `-0.01em` | Card `h3` headings |
| Body | `text-role-body` | `1rem` (`16px`) | `1.5` | `400` | `0em` | Default prose and table copy |
| Secondary or caption | `text-role-caption` | `0.875rem` (`14px`) | `1.4` | `400` | `0em` | Metadata, hints, helper lines |
| Numeric (`tabular-nums`) | `text-role-numeric` | `0.9375rem` (`15px`) | `1.4` | `500` | `0em` | Add `tabular-nums` on financial figures |
| Mono formula | `text-role-formula` | `0.875rem` (`14px`) | `1.5` | `400` | `0em` | Add `font-mono` and `text-formula` |

## Usability and accessibility rules

- **WCAG AA contrast.** Body text maintains at least `4.5:1` contrast against its background. Large text (`24px` regular or `18.66px` bold) and interactive component boundaries (input borders, control outlines, focus rings) maintain at least `3:1` contrast.
- **Target sizes.** Primary buttons, form inputs, and top-level controls require at least `44x44px` (`min-h-11 min-w-11`). Dense inline controls such as disclosure triggers and compact table filter chips require at least `24x24px` (`min-h-6 min-w-6`).
- **Focus indicators.** Never remove focus outlines without a high-contrast replacement. Use `:focus-visible` with `.lm-focus-ring` (`2px` solid `--lm-edge-focus` with `2px` offset) so keyboard focus reaches `19.06:1` on canvas and survives Forced Colors Mode.
- **Semantic structure.** Place all content inside `<header>`, `<nav>`, `<main>`, and `<footer>` landmarks with one `<main>` and one `<h1>` per page. Keep heading levels sequential (`h1` to `h2` to `h3`) without skipping levels. Use `<th scope="col">` and `<th scope="colgroup">` in data tables.
- **Motion.** Respect `@media (prefers-reduced-motion: reduce)` by disabling spinner rotation, skeleton shimmer, and cell reveal animations.

## Color and surface tokens

Dark mode (`color-scheme: dark`) is the default so future light-mode work (`#204`) requires remapping `:root` variables in `frontend/app/globals.css` rather than editing components. Existing `--lm-*` token names stay supported while new semantic tokens cover text hierarchy, interactive surfaces, and table borders. ESLint (`haystack/no-raw-color-classes`) forbids raw Tailwind palette classes and hex literals across `frontend/app/**/*.tsx`, with only `frontend/app/[ticker]/opengraph-image.tsx` exempt because `next/og` `ImageResponse` requires inline hex strings.

### Surfaces

| CSS variable | Tailwind utility | Value | Role |
|---|---|---|---|
| `--lm-canvas` | `bg-canvas` | `#09090b` | Root page background |
| `--lm-surface` | `bg-surface` | `#18181b` | Cards, inputs, alternating table rows |
| `--lm-surface-muted` | `bg-surface-muted` | `rgb(24 24 27 / 0.6)` | Quiet elevated panels |
| `--lm-surface-hover` | `bg-surface-hover` | `#27272a` | Control hover background |
| `--lm-surface-active` | `bg-surface-active` | `#3f3f46` | Active or pressed surface |
| `--lm-surface-stripe` | `bg-surface-stripe` | `rgb(161 161 170 / 0.04)` | Alternating table column tint |

### Text hierarchy

| CSS variable | Tailwind utility | Value | Contrast on canvas | Contrast on surface | Role |
|---|---|---|---|---|---|
| `--lm-foreground` | `text-foreground` | `#fafafa` | `19.06:1` | `16.97:1` | Primary ink (legacy alias) |
| `--lm-text-strong` | `text-strong` | `#fafafa` | `19.06:1` | `16.97:1` | Headings, active labels, key numbers |
| `--lm-text-body` | `text-body` | `#d4d4d8` | `13.46:1` | `11.99:1` | Body copy, table cell values |
| `--lm-formula` | `text-formula` | `#e4e4e7` | `15.68:1` | `13.96:1` | Monospace formulas |
| `--lm-muted` | `text-muted` | `#a1a1aa` | `7.76:1` | `6.91:1` | Secondary prose, column headers (also `5.81:1` on hover) |
| `--lm-muted-2` | `text-muted-2` | `#8b8b94` | `5.89:1` | `5.25:1` | Subtle notes (legacy alias) |
| `--lm-text-subtle` | `text-subtle` | `#8b8b94` | `5.89:1` | `5.25:1` | Placeholders, timestamps, caveats on canvas or surface |

### Accents, status, borders, and focus

| CSS variable | Tailwind utility | Value | Role |
|---|---|---|---|
| `--lm-accent` | `bg-accent` | `#fafafa` | Primary CTA fill |
| `--lm-accent-hover` | `bg-accent-hover` | `#e4e4e7` | Primary CTA hover fill |
| `--lm-accent-fg` | `text-accent-fg` | `#09090b` | Text on primary CTA (`19.06:1` on accent) |
| `--lm-danger` | `text-danger` and `border-danger` | `#f87171` | Error text (`7.19:1` on canvas) and invalid borders |
| `--lm-chart-baseline` | `bg-chart-baseline` and `stroke-chart-baseline` | `#60a5fa` | Backtest equal-weight baseline chart series |
| `--lm-edge` | `border-edge` | `#27272a` | Structural card and section hairline |
| `--lm-edge-strong` | `border-edge-strong` | `#3f3f46` | Emphasized divider |
| `--lm-edge-control` | `border-edge-control` | `#71717a` | Interactive control boundary (`4.12:1` on canvas, `3.67:1` on surface) |
| `--lm-edge-focus` | `outline-edge-focus` | `#fafafa` | Keyboard `:focus-visible` ring (`19.06:1` on canvas) |
| `--lm-table-border` | `border-table-border` | `#27272a` | Table header and row divider |
| `--lm-table-border-subtle` | `border-table-border-subtle` | `rgb(39 39 42 / 0.4)` | Table column hairline |
| `--lm-table-border-group` | `border-table-border-group` | `#52525b` | Table group section top border |

### Radii and targets

| CSS variable | Tailwind utility | Value | Role |
|---|---|---|---|
| `--lm-radius-card` | `rounded-card` | `0.5rem` (`8px`) | Cards and framed containers |
| `--lm-radius-control-md` | `rounded-control-md` | `0.5rem` (`8px`) | Compact buttons and form controls |
| `--lm-radius-control` | `rounded-control` | `1rem` (`16px`) | Mobile hero search controls |
| `--lm-radius-control-sm` | `rounded-control-sm` | `1.5rem` (`24px`) | Desktop hero search controls |
| `--lm-radius-pill` | `rounded-pill` | `9999px` | Pills and round indicators |
| `--lm-target-primary` | `min-h-11 min-w-11` | `2.75rem` (`44px`) | Minimum primary touch target |
| `--lm-target-inline` | `min-h-6 min-w-6` | `1.5rem` (`24px`) | Minimum dense inline target |
