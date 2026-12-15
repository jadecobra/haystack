/** Pure helpers for search-engine surfaces: sitemap paths and the server-rendered ticker summary (#321). */

export const SITE_ORIGIN = "https://longmuch.com";

export type SeoScreenRow = {
  ticker?: unknown;
  name?: unknown;
  sector?: unknown;
  index?: unknown;
  oe_yield?: unknown;
  payback_years?: unknown;
  ni_margin?: unknown;
  price?: unknown;
  fy?: unknown;
  price_as_of?: unknown;
};

export type TickerSeoSummary = {
  ticker: string;
  name: string;
  sector: string | null;
  indexLabel: string | null;
  oeYieldPct: string | null;
  paybackYears: string | null;
  netMarginPct: string | null;
  price: string | null;
  fiscalYear: number | null;
  priceAsOf: string | null;
};

const INDEX_LABELS: Record<string, string> = {
  sp500: "S&P 500",
  sp400: "S&P 400",
  sp600: "S&P 600",
};

function finite(v: unknown): number | null {
  return typeof v === "number" && Number.isFinite(v) ? v : null;
}

function text(v: unknown): string | null {
  return typeof v === "string" && v.trim() ? v.trim() : null;
}

/** Summary block for a screen row, or null when the ticker is not in the screen file. */
export function tickerSeoSummary(rows: unknown, ticker: string): TickerSeoSummary | null {
  const want = ticker.trim().toUpperCase();
  if (!want || !Array.isArray(rows)) return null;
  for (const r of rows as SeoScreenRow[]) {
    if (typeof r !== "object" || r === null) continue;
    const t = text(r.ticker);
    if (!t || t.toUpperCase() !== want) continue;
    const name = text(r.name);
    if (!name) return null;
    const oe = finite(r.oe_yield);
    const payback = finite(r.payback_years);
    const margin = finite(r.ni_margin);
    const price = finite(r.price);
    const asOf = text(r.price_as_of);
    return {
      ticker: want,
      name,
      sector: text(r.sector),
      indexLabel: typeof r.index === "string" ? (INDEX_LABELS[r.index] ?? null) : null,
      oeYieldPct: oe === null ? null : `${(oe * 100).toFixed(1)}%`,
      paybackYears: payback === null ? null : payback.toFixed(1),
      netMarginPct: margin === null ? null : `${(margin * 100).toFixed(1)}%`,
      price: price === null ? null : `$${price.toFixed(2)}`,
      fiscalYear: finite(r.fy),
      priceAsOf: asOf && /^\d{4}-\d{2}-\d{2}$/.test(asOf) ? asOf : null,
    };
  }
  return null;
}

/** One plain-text sentence listing the headline numbers that exist. */
export function tickerSeoSentence(s: TickerSeoSummary): string {
  const bits: string[] = [];
  if (s.oeYieldPct) bits.push(`a conservative owner-earnings yield of ${s.oeYieldPct}`);
  if (s.paybackYears) bits.push(`an owner-earnings payback of ${s.paybackYears} years`);
  if (s.netMarginPct) bits.push(`a net margin of ${s.netMarginPct}`);
  if (bits.length === 0) {
    return `${s.name} has no ranked owner-earnings yield in the latest screen.`;
  }
  const price = s.price
    ? ` at a price of ${s.price}${s.priceAsOf ? ` as of ${s.priceAsOf}` : ""}`
    : "";
  const fy = s.fiscalYear ? ` (fiscal year ${s.fiscalYear})` : "";
  return `${s.name} shows ${bits.join(", ")}${price}${fy}.`;
}

/** Ticker -> URL path, encoding characters like the dot in BRK.B only when needed. */
export function tickerPath(ticker: string): string {
  return `/${encodeURIComponent(ticker)}`;
}

/** Sorted unique tickers from the screen rows. */
export function screenTickers(rows: unknown): string[] {
  if (!Array.isArray(rows)) return [];
  const seen = new Set<string>();
  for (const r of rows as SeoScreenRow[]) {
    const t = typeof r === "object" && r !== null ? text(r.ticker) : null;
    if (t) seen.add(t.toUpperCase());
  }
  return [...seen].sort();
}

/** Every sitemap path: static pages, sector pages, then one per ticker. */
export function sitemapPaths(sectorPaths: string[], tickers: string[]): string[] {
  return ["/", "/screen", "/sectors", ...sectorPaths, ...tickers.map(tickerPath)];
}
