/** Normalize a path/search segment to an uppercase ticker, or null if reserved/nonsense. */
export function normalizeTickerSegment(raw: string): string | null {
  let decoded = raw;
  try {
    decoded = decodeURIComponent(raw);
  } catch {
    return null;
  }
  const symbol = decoded.toUpperCase().trim();
  if (!symbol) return null;
  if (symbol === '.' || symbol === '..') return null;
  if (/[/\\]/.test(symbol)) return null;
  // File names (robots.txt, sitemap.xml) are not tickers. Class-share tickers
  // (BRK.B, CWEN.A) end in a 1-2 letter suffix; anything else with a dot is a file.
  if (symbol.includes('.') && !/^[A-Z0-9]+\.[A-Z]{1,2}$/.test(symbol)) return null;
  // Static app folders already win over [ticker]; reject as a safety net.
  if (symbol === 'API' || symbol === 'DOCS') return null;
  return symbol;
}
