import { isDebtFree, isFinancialsSector } from "./debtFilter.ts";
import { parseSectorSnapshot, type SectorRow } from "./sectorTable.ts";

export const WELCOME_EMAIL_FROM = "LongMuch <newsletter@longmuch.com>";
export const WELCOME_EMAIL_SUBJECT =
  "Welcome to LongMuch: this week's top no-debt OE yield";
export const WELCOME_EMAIL_SITE_ORIGIN = "https://longmuch.com";
export const WELCOME_DEBT_NOTE =
  "debt-free per reported XBRL; financials excluded.";
export const WELCOME_CADENCE_NOTE =
  "LongMuch sends one email a week. Every weekly email has a one-click unsubscribe link.";

export type WelcomeEmailContent = {
  html: string;
  text: string;
};

export type PickEmailOptions = {
  title: string;
  heading: string;
  leadHtml: string;
  leadText: string;
  footerHtml: string;
  footerText: string;
};

function escapeHtml(value: string): string {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function formatPercent(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    return "—";
  }
  return `${(value * 100).toFixed(2)}%`;
}

function formatMoney(value: number | null | undefined): string {
  if (typeof value !== "number" || !Number.isFinite(value)) {
    return "—";
  }
  return `$${value.toFixed(2)}`;
}

function normalizePriceAsOf(value: string | null | undefined): string {
  const trimmed = value?.trim();
  return trimmed ? trimmed : "—";
}

function normalizeName(value: string | null | undefined): string | null {
  const trimmed = value?.replaceAll("\u00a0", " ").trim();
  return trimmed ? trimmed : null;
}

export function pickTopNoDebtRow(rawSnapshot: unknown): SectorRow | null {
  const snap = parseSectorSnapshot(rawSnapshot);
  if (!snap || snap.stale) {
    return null;
  }

  let best: SectorRow | null = null;
  for (const row of snap.rows) {
    if (!isDebtFree(row) || isFinancialsSector(row.sector)) {
      continue;
    }
    if (row.oe_yield === null || !Number.isFinite(row.oe_yield)) {
      continue;
    }
    if (
      best === null ||
      row.oe_yield > (best.oe_yield as number) ||
      (row.oe_yield === (best.oe_yield as number) &&
        row.ticker.localeCompare(best.ticker) < 0)
    ) {
      best = row;
    }
  }

  if (best === null) {
    return null;
  }
  if (best.price_as_of == null && snap.priceAsOf != null) {
    return { ...best, price_as_of: snap.priceAsOf };
  }
  return best;
}

function renderDocument(title: string, bodyHtml: string): string {
  return [
    "<!doctype html>",
    '<html lang="en">',
    "<head>",
    '<meta charset="utf-8">',
    '<meta name="viewport" content="width=device-width,initial-scale=1">',
    `<title>${escapeHtml(title)}</title>`,
    "</head>",
    '<body style="margin:0;padding:0;background-color:#f4f4f5;color:#09090b;font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',Helvetica,Arial,sans-serif;-webkit-font-smoothing:antialiased;">',
    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="width:100%;background-color:#f4f4f5;">',
    "<tr>",
    '<td align="center" style="padding:28px 16px;">',
    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="width:100%;max-width:560px;margin:0 auto;background-color:#ffffff;border:1px solid #e4e4e7;border-radius:10px;border-collapse:separate;">',
    bodyHtml,
    "</table>",
    "</td>",
    "</tr>",
    "</table>",
    "</body>",
    "</html>",
  ].join("");
}

function metricCellHtml(label: string, value: string, alignRight: boolean): string {
  const align = alignRight ? "right" : "left";
  return `<td valign="top" style="width:50%;padding:12px 14px;text-align:${align};border-bottom:1px solid #e4e4e7;"><div style="font-size:12px;line-height:1.3;color:#52525b;margin:0 0 4px 0;">${escapeHtml(label)}</div><div style="font-size:18px;line-height:1.25;font-weight:600;color:#09090b;font-variant-numeric:tabular-nums;margin:0;">${escapeHtml(value)}</div></td>`;
}

export function renderPickEmail(
  row: SectorRow,
  options: PickEmailOptions,
): WelcomeEmailContent {
  const ticker = row.ticker.toUpperCase();
  const name = normalizeName(row.name);
  const tickerUrl = `${WELCOME_EMAIL_SITE_ORIGIN}/${encodeURIComponent(ticker)}`;
  const oeYield = formatPercent(row.oe_yield);
  const oePerShare = formatMoney(row.oe_per_share);
  const price = formatMoney(row.price);
  const priceAsOf = normalizePriceAsOf(row.price_as_of);

  const safeTicker = escapeHtml(ticker);
  const safeName = name ? escapeHtml(name) : null;
  const headingSuffix = name ? ` &middot; ${safeName}` : "";

  const html = renderDocument(
    options.title,
    [
      "<tr>",
      '<td style="padding:28px 24px 18px 24px;">',
      '<p style="margin:0 0 12px 0;font-size:13px;font-weight:600;letter-spacing:0.06em;text-transform:uppercase;color:#52525b;">LongMuch</p>',
      `<h1 style="margin:0 0 10px 0;font-size:24px;line-height:1.25;font-weight:700;letter-spacing:-0.02em;color:#09090b;">${escapeHtml(options.heading)}</h1>`,
      `<p style="margin:0;font-size:15px;line-height:1.55;color:#27272a;">${options.leadHtml}</p>`,
      "</td>",
      "</tr>",
      "<tr>",
      '<td style="padding:0 24px 22px 24px;">',
      '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="width:100%;border:1px solid #e4e4e7;border-radius:8px;border-collapse:separate;background-color:#fafafa;">',
      "<tr>",
      `<td colspan="2" style="padding:16px 14px 12px 14px;border-bottom:1px solid #e4e4e7;"><div style="font-size:12px;line-height:1.3;color:#52525b;margin:0 0 4px 0;">Top no-debt pick</div><div style="font-size:20px;line-height:1.3;font-weight:700;color:#09090b;word-break:break-word;margin:0;">${safeTicker}${headingSuffix}</div></td>`,
      "</tr>",
      "<tr>",
      metricCellHtml("OE yield", oeYield, false),
      metricCellHtml("OE / share", oePerShare, true),
      "</tr>",
      "<tr>",
      `<td valign="top" style="width:50%;padding:12px 14px;text-align:left;"><div style="font-size:12px;line-height:1.3;color:#52525b;margin:0 0 4px 0;">Price</div><div style="font-size:18px;line-height:1.25;font-weight:600;color:#09090b;font-variant-numeric:tabular-nums;margin:0;">${escapeHtml(price)}</div></td>`,
      `<td valign="top" style="width:50%;padding:12px 14px;text-align:right;"><div style="font-size:12px;line-height:1.3;color:#52525b;margin:0 0 4px 0;">Price as of</div><div style="font-size:18px;line-height:1.25;font-weight:600;color:#09090b;font-variant-numeric:tabular-nums;margin:0;">${escapeHtml(priceAsOf)}</div></td>`,
      "</tr>",
      "</table>",
      `<p style="margin:18px 0 12px 0;"><a href="${tickerUrl}" style="display:inline-block;padding:11px 18px;background-color:#09090b;color:#fafafa;text-decoration:none;font-size:14px;font-weight:600;border-radius:6px;">View ${safeTicker} on LongMuch</a></p>`,
      `<p style="margin:0;font-size:13px;line-height:1.5;color:#52525b;">${escapeHtml(WELCOME_DEBT_NOTE)}</p>`,
      "</td>",
      "</tr>",
      "<tr>",
      '<td style="padding:16px 24px 24px 24px;border-top:1px solid #e4e4e7;">',
      `<p style="margin:0;font-size:13px;line-height:1.5;color:#52525b;">${options.footerHtml}</p>`,
      "</td>",
      "</tr>",
    ].join(""),
  );

  const pickTitle = name ? `${ticker} - ${name}` : ticker;
  const text = [
    options.heading,
    "",
    options.leadText,
    pickTitle,
    `OE yield: ${oeYield}`,
    `OE / share: ${oePerShare}`,
    `Price: ${price}`,
    `Price as of: ${priceAsOf}`,
    `View ${ticker}: ${tickerUrl}`,
    "",
    WELCOME_DEBT_NOTE,
    options.footerText,
  ].join("\n");

  return { html, text };
}

export function buildWelcomeEmail(row: SectorRow | null): WelcomeEmailContent {
  if (row === null) {
    const html = renderDocument(
      WELCOME_EMAIL_SUBJECT,
      [
        "<tr>",
        '<td style="padding:28px 24px 20px 24px;">',
        '<p style="margin:0 0 12px 0;font-size:13px;font-weight:600;letter-spacing:0.06em;text-transform:uppercase;color:#52525b;">LongMuch</p>',
        '<h1 style="margin:0 0 12px 0;font-size:24px;line-height:1.25;font-weight:700;letter-spacing:-0.02em;color:#09090b;">Welcome to LongMuch.</h1>',
        '<p style="margin:0 0 20px 0;font-size:15px;line-height:1.6;color:#27272a;">You are on the list for annual SEC 10-K owner-earnings breakdowns.</p>',
        `<p style="margin:0;"><a href="${WELCOME_EMAIL_SITE_ORIGIN}" style="display:inline-block;padding:11px 18px;background-color:#09090b;color:#fafafa;text-decoration:none;font-size:14px;font-weight:600;border-radius:6px;">Open LongMuch</a></p>`,
        "</td>",
        "</tr>",
        "<tr>",
        '<td style="padding:16px 24px 24px 24px;border-top:1px solid #e4e4e7;">',
        `<p style="margin:0;font-size:13px;line-height:1.5;color:#52525b;">${escapeHtml(WELCOME_CADENCE_NOTE)}</p>`,
        "</td>",
        "</tr>",
      ].join(""),
    );

    const text = [
      "Welcome to LongMuch.",
      "",
      "You are on the list for annual SEC 10-K owner-earnings breakdowns.",
      WELCOME_EMAIL_SITE_ORIGIN,
      "",
      WELCOME_CADENCE_NOTE,
    ].join("\n");

    return { html, text };
  }

  return renderPickEmail(row, {
    title: WELCOME_EMAIL_SUBJECT,
    heading: "Welcome to LongMuch.",
    leadHtml:
      "Here is this week&#39;s top S&amp;P 500 owner-earnings yield company with no debt.",
    leadText: "This week's top no-debt OE yield:",
    footerHtml: escapeHtml(WELCOME_CADENCE_NOTE),
    footerText: WELCOME_CADENCE_NOTE,
  });
}
