import { timingSafeEqual } from "node:crypto";
import type { Analysis, MetricRow } from "./analysis.ts";
import {
  groupForTicker,
  parseSectorSnapshot,
  type SectorRow,
} from "./sectorTable.ts";
import {
  buildTickerReport,
  type TickerReport,
  type TickerReportPeerRow,
} from "./tickerReport.ts";
import {
  WELCOME_DEBT_NOTE,
  WELCOME_EMAIL_FROM,
  WELCOME_EMAIL_SITE_ORIGIN,
  pickTopNoDebtRow,
  type WelcomeEmailContent,
} from "./welcomeEmail.ts";

export const RESEND_BROADCASTS_URL = "https://api.resend.com/broadcasts";
export const WEEKLY_EMAIL_FROM = WELCOME_EMAIL_FROM;
export const WEEKLY_EMAIL_HEADING = "This week on LongMuch";
export const WEEKLY_EMAIL_SUBJECT =
  "This week on LongMuch: top debt-free Owner Earnings yield";
export const RESEND_UNSUBSCRIBE_URL = "{{{RESEND_UNSUBSCRIBE_URL}}}";
export const WEEKLY_TIMEOUT_MS = 10_000;

const MAX_BROADCAST_LIST_PAGES = 10;

export type WeeklySnapshotMeta = {
  priceAsOf?: string | null;
  treasuryPct?: number | null;
  treasuryAsOf?: string | null;
  peers?: SectorRow[];
};

export type WeeklyBroadcastDeps = {
  env?: Record<string, string | undefined>;
  fetchFn?: typeof fetch;
  loadSnapshot?: () => Promise<unknown>;
  now?: () => Date;
  log?: (message: string) => void;
  logError?: (message: string) => void;
  timeoutMs?: number;
};

function isoWeekUtc(date: Date): string {
  const thursday = new Date(
    Date.UTC(date.getUTCFullYear(), date.getUTCMonth(), date.getUTCDate()),
  );
  const isoDay = thursday.getUTCDay() === 0 ? 7 : thursday.getUTCDay();
  thursday.setUTCDate(thursday.getUTCDate() + 4 - isoDay);
  const weekYear = thursday.getUTCFullYear();
  const yearStart = new Date(Date.UTC(weekYear, 0, 1));
  const weekNumber = Math.ceil(
    ((thursday.getTime() - yearStart.getTime()) / 86_400_000 + 1) / 7,
  );
  return `${weekYear}-W${String(weekNumber).padStart(2, "0")}`;
}

export { isoWeekUtc };

export function isoWeekFridayUtc(date: Date): string {
  const friday = new Date(
    Date.UTC(date.getUTCFullYear(), date.getUTCMonth(), date.getUTCDate()),
  );
  const isoDay = friday.getUTCDay() === 0 ? 7 : friday.getUTCDay();
  friday.setUTCDate(friday.getUTCDate() + 5 - isoDay);
  const year = friday.getUTCFullYear();
  const month = String(friday.getUTCMonth() + 1).padStart(2, "0");
  const day = String(friday.getUTCDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

export function buildWeeklyBroadcastName(date: Date, isTest: boolean): string {
  const base = `LongMuch weekly ${isoWeekUtc(date)}`;
  return isTest ? `${base}-test-${date.getTime()}` : base;
}

function escapeHtml(value: string): string {
  return value
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

function finiteOrNull(value: number | null | undefined): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function normalizeText(value: string | null | undefined): string | null {
  const trimmed = value?.replaceAll("\u00a0", " ").trim();
  return trimmed ? trimmed : null;
}

function formatMoney(value: number | null | undefined): string {
  const num = finiteOrNull(value);
  return num === null ? "—" : `$${num.toFixed(2)}`;
}

function formatYieldPct(value: number | null | undefined): string {
  const num = finiteOrNull(value);
  return num === null ? "—" : `${(num * 100).toFixed(2)}%`;
}

function formatRatePct(value: number | null | undefined): string {
  const num = finiteOrNull(value);
  return num === null ? "—" : `${num.toFixed(2)}%`;
}

function formatYears(value: number | null | undefined): string {
  const num = finiteOrNull(value);
  return num === null ? "—" : num.toFixed(1);
}

function formatCents(value: number | null | undefined): string {
  const num = finiteOrNull(value);
  return num === null ? "—" : num.toFixed(1);
}

function formatDebtCell(row: TickerReportPeerRow): string {
  if (row.debtState === "zero") {
    return "0 (no debt)";
  }
  if (row.debtState === "positive" && row.debtToEquity !== null) {
    return row.debtToEquity.toFixed(2);
  }
  return "—";
}

function buildAnalysisFromSectorRow(
  row: SectorRow,
  snapshotMeta?: WeeklySnapshotMeta,
): Analysis {
  const ticker = row.ticker.toUpperCase();
  const price = finiteOrNull(row.price);
  const priceAsOf =
    normalizeText(snapshotMeta?.priceAsOf) ?? normalizeText(row.price_as_of);
  const treasuryPct = finiteOrNull(snapshotMeta?.treasuryPct);
  const treasuryAsOf = normalizeText(snapshotMeta?.treasuryAsOf) ?? priceAsOf;
  const treasuryYears =
    treasuryPct !== null && treasuryPct > 0 ? 100 / treasuryPct : null;

  const oePerShareRaw = finiteOrNull(row.oe_per_share);
  const oePerShareLatest =
    row.oe_yield_latest != null && price !== null
      ? row.oe_yield_latest * price
      : oePerShareRaw;
  const oePerShareAvg =
    row.oe_yield != null && price !== null
      ? row.oe_yield * price
      : oePerShareRaw;

  const yearsAtLatest =
    row.oe_yield_latest != null && row.oe_yield_latest > 0
      ? 1 / row.oe_yield_latest
      : oePerShareLatest !== null && oePerShareLatest > 0 && price !== null
        ? price / oePerShareLatest
        : finiteOrNull(row.payback_years);
  const yearsAtAvg =
    row.oe_yield != null && row.oe_yield > 0
      ? 1 / row.oe_yield
      : finiteOrNull(row.payback_years);
  const yearsConservative =
    finiteOrNull(row.payback_cons) ?? finiteOrNull(row.payback_years);
  const avgYears = finiteOrNull(row.years);
  const conservativeBasis =
    normalizeText(row.oe_yield_basis) ??
    normalizeText(row.payback_basis) ??
    (avgYears !== null && avgYears > 0 ? `${avgYears}y avg` : null);
  const paysBack =
    (oePerShareLatest !== null && oePerShareLatest > 0) ||
    (oePerShareAvg !== null && oePerShareAvg > 0);

  const fy = finiteOrNull(row.fy);
  const yearKey = fy !== null ? String(fy) : null;
  const metricRows: MetricRow[] = [];
  if (yearKey) {
    const oeForYear = oePerShareLatest ?? oePerShareAvg;
    if (oeForYear !== null) {
      metricRows.push({
        metric: "Owner Earnings per Share",
        values: { [yearKey]: formatMoney(oeForYear) },
        raw: { [yearKey]: oeForYear },
      });
    }
    if (treasuryPct !== null) {
      metricRows.push({
        metric: "30 Year Treasury (DGS30)",
        values: { [yearKey]: formatRatePct(treasuryPct) },
        raw: { [yearKey]: treasuryPct },
      });
    }
    if (oeForYear !== null && treasuryPct !== null && treasuryPct > 0) {
      const implied = oeForYear / (treasuryPct / 100);
      metricRows.push({
        metric: "Owner Earnings / 30 Year Treasury per Share",
        values: { [yearKey]: formatMoney(implied) },
        raw: { [yearKey]: implied },
      });
    }
  }

  const sector = normalizeText(row.sector);
  const subIndustry = normalizeText(row.sub_industry);
  const peerCandidates = snapshotMeta?.peers ?? [];
  const otherPeers = peerCandidates
    .filter((candidate) => candidate.ticker.toUpperCase() !== ticker)
    .map((candidate) => ({ ...candidate, current: false }));
  const currentPeerRow: SectorRow = { ...row, ticker, current: true };
  const allPeerRows = [currentPeerRow, ...otherPeers];

  return {
    ticker,
    company_name: normalizeText(row.name),
    years: yearKey ? [yearKey] : [],
    rows: metricRows,
    treasury_dgs30_pct: treasuryPct,
    treasury_dgs30_as_of: treasuryAsOf,
    previous_close: price,
    previous_close_as_of: priceAsOf,
    oe_basis_note: normalizeText(row.oe_basis_note),
    payback:
      price !== null
        ? {
            price,
            oe_per_share_latest: oePerShareLatest,
            oe_per_share_5y_avg: oePerShareAvg,
            years_at_latest: yearsAtLatest,
            years_at_5y_avg: yearsAtAvg,
            years_conservative: yearsConservative,
            conservative_basis: conservativeBasis,
            oe_avg_years: avgYears,
            treasury_years: treasuryYears,
            pays_back: paysBack,
          }
        : null,
    classification:
      sector || subIndustry
        ? {
            scheme: "gics",
            sector,
            industry: subIndustry,
            sic: finiteOrNull(row.sic),
            sic_description: null,
            link: null,
          }
        : null,
    peers: {
      basis: "gics",
      group: sector ?? "",
      sub_industry: subIndustry ?? sector ?? "",
      fallback: false,
      total: allPeerRows.length,
      peers: allPeerRows.map((item) => ({
        ticker: item.ticker.toUpperCase(),
        name: normalizeText(item.name),
      })),
      rows: allPeerRows,
    },
  };
}

function sectionHeadingHtml(text: string): string {
  return `<h2 style="margin:24px 0 8px 0;font-size:17px;line-height:1.3;font-weight:700;color:#09090b;border-top:1px solid #e4e4e7;padding-top:18px;">${escapeHtml(text)}</h2>`;
}

function paragraphHtml(text: string, margin = "0 0 10px 0"): string {
  return `<p style="margin:${margin};font-size:14px;line-height:1.55;color:#27272a;">${text}</p>`;
}

function tableCellHtml(
  content: string,
  options: { align?: "left" | "right"; bold?: boolean; muted?: boolean } = {},
): string {
  const align = options.align ?? "left";
  const weight = options.bold ? "700" : "400";
  const color = options.muted ? "#52525b" : "#09090b";
  return `<td style="padding:8px 8px;border-bottom:1px solid #e4e4e7;text-align:${align};font-size:12px;line-height:1.35;font-weight:${weight};color:${color};font-variant-numeric:tabular-nums;">${content}</td>`;
}

function tableHeaderHtml(label: string, align: "left" | "right" = "left"): string {
  return `<th style="padding:8px 8px;border-bottom:1px solid #d4d4d8;text-align:${align};font-size:11px;line-height:1.3;font-weight:600;color:#52525b;background-color:#fafafa;">${escapeHtml(label)}</th>`;
}

function renderReportEmailHtml(report: TickerReport): string {
  const ticker = report.price.ticker;
  const companyName = report.price.companyName ?? ticker;
  const price = formatMoney(report.price.price);
  const priceAsOf = report.price.priceAsOf ?? "—";
  const treasuryAsOf = report.dollar.treasuryAsOf ?? priceAsOf;
  const treasuryPct = formatRatePct(report.dollar.treasuryPct);
  const treasuryYears = formatYears(report.dollar.treasuryYears);
  const latestYield = formatYieldPct(report.dollar.latestYield);
  const latestPayback = formatYears(report.dollar.latestPaybackYears);
  const avgYield = formatYieldPct(report.dollar.avgYield);
  const avgPayback = formatYears(report.dollar.avgPaybackYears);
  const consYield = formatYieldPct(report.dollar.conservativeYield);
  const consPayback = formatYears(report.dollar.conservativePaybackYears);
  const consBasis = report.dollar.conservativeBasis ?? "conservative";
  const consCents = formatCents(report.dollar.conservativeCentsPerDollar);
  const consOePerShare = formatMoney(report.dollar.conservativeOePerShare);
  const treasuryCents = formatCents(report.dollar.treasuryCentsPerDollar);
  const latestFyLabel = report.dollar.latestFiscalYear
    ? `FY${report.dollar.latestFiscalYear} 10-K`
    : "Latest 10-K";

  const safeTicker = escapeHtml(ticker);
  const safeCompany = escapeHtml(companyName);
  const safePrice = escapeHtml(price);
  const safePriceAsOf = escapeHtml(priceAsOf);
  const safeTreasuryAsOf = escapeHtml(treasuryAsOf);
  const safeConsBasis = escapeHtml(consBasis);
  const tickerUrl = `${WELCOME_EMAIL_SITE_ORIGIN}/${encodeURIComponent(ticker)}`;
  const safeTickerUrl = escapeHtml(tickerUrl);

  const sector = report.business.classification?.sector ?? null;
  const subIndustry = report.business.classification?.industry ?? null;
  const schemeLabel = report.business.classification?.schemeLabel ?? "GICS";
  const sectorHtml =
    sector && report.business.sectorSlug
      ? `<a href="${escapeHtml(`${WELCOME_EMAIL_SITE_ORIGIN}/sector/${report.business.sectorSlug}`)}" style="color:#09090b;text-decoration:underline;">${escapeHtml(sector)}</a>`
      : escapeHtml(sector ?? "—");
  const industryLine = [
    sectorHtml,
    subIndustry ? escapeHtml(subIndustry) : null,
  ]
    .filter(Boolean)
    .join(", ");

  const spreadLine =
    report.dollar.spreadCentsPerDollar !== null
      ? `At ${safePrice}, I accept <strong>${escapeHtml(Math.abs(report.dollar.spreadCentsPerDollar).toFixed(1))} cents ${report.dollar.spreadCentsPerDollar >= 0 ? "more" : "less"}</strong> cash per dollar each year than the 30-year Treasury pays.`
      : `Treasury yield data is omitted from the daily snapshot; check the full comparison on <a href="${safeTickerUrl}" style="color:#09090b;text-decoration:underline;">longmuch.com/${safeTicker}</a>.`;

  const peerRowsHtml = report.peers.rows
    .map((peer) => {
      const bold = peer.current;
      return [
        "<tr>",
        tableCellHtml(escapeHtml(peer.ticker), { bold }),
        tableCellHtml(escapeHtml(peer.name ?? "—"), { bold }),
        tableCellHtml(escapeHtml(formatMoney(peer.price)), {
          align: "right",
          bold,
        }),
        tableCellHtml(escapeHtml(formatYieldPct(peer.oeYieldCons)), {
          align: "right",
          bold,
        }),
        tableCellHtml(escapeHtml(peer.oeYieldBasis ?? "—"), { bold }),
        tableCellHtml(escapeHtml(formatYears(peer.paybackCons)), {
          align: "right",
          bold,
        }),
        tableCellHtml(escapeHtml(formatDebtCell(peer)), {
          align: "right",
          bold,
        }),
        "</tr>",
      ].join("");
    })
    .join("");

  const historyRowsHtml =
    report.history.rows.length > 0
      ? report.history.rows
          .map((item) =>
            [
              "<tr>",
              tableCellHtml(escapeHtml(item.year)),
              tableCellHtml(
                escapeHtml(item.oePerShareDisplay ?? formatMoney(item.oePerShare)),
                { align: "right" },
              ),
              tableCellHtml(
                escapeHtml(item.treasuryDisplay ?? formatRatePct(item.treasuryPct)),
                { align: "right" },
              ),
              tableCellHtml(
                escapeHtml(
                  item.impliedValueDisplay ?? formatMoney(item.impliedValuePerShare),
                ),
                { align: "right" },
              ),
              tableCellHtml(escapeHtml(formatMoney(item.fiscalYearEndPrice)), {
                align: "right",
              }),
              tableCellHtml(
                item.pctDiff !== null
                  ? escapeHtml(`${(item.pctDiff * 100).toFixed(1)}%`)
                  : "—",
                { align: "right" },
              ),
              "</tr>",
            ].join(""),
          )
          .join("")
      : `<tr><td colspan="6" style="padding:10px 8px;border-bottom:1px solid #e4e4e7;font-size:12px;color:#52525b;">Multi-year 10-K history is available on ${safeTickerUrl}.</td></tr>`;

  const debtSummary =
    report.peers.rows.find((r) => r.current)?.debtState === "zero"
      ? "zero reported debt"
      : "reported balance-sheet debt";
  const basisNote = report.value.oeBasisNote
    ? ` Basis note: ${escapeHtml(report.value.oeBasisNote)}.`
    : "";
  const preheader = `"Price is what you pay, value is what you get." Here is what $1 of ${companyName} actually earns.`;

  return [
    "<!doctype html>",
    '<html lang="en">',
    "<head>",
    '<meta charset="utf-8">',
    '<meta name="viewport" content="width=device-width,initial-scale=1">',
    `<title>${escapeHtml(WEEKLY_EMAIL_SUBJECT)}</title>`,
    "</head>",
    '<body style="margin:0;padding:0;background-color:#f4f4f5;color:#09090b;font-family:-apple-system,BlinkMacSystemFont,\'Segoe UI\',Helvetica,Arial,sans-serif;-webkit-font-smoothing:antialiased;">',
    `<div style="display:none;max-height:0;overflow:hidden;opacity:0;">${escapeHtml(preheader)}</div>`,
    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="width:100%;background-color:#f4f4f5;">',
    "<tr>",
    '<td align="center" style="padding:24px 12px;">',
    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="width:100%;max-width:600px;margin:0 auto;background-color:#ffffff;border:1px solid #e4e4e7;border-radius:10px;border-collapse:separate;">',
    "<tr>",
    '<td style="padding:24px 24px 20px 24px;">',
    '<p style="margin:0 0 8px 0;font-size:12px;font-weight:600;letter-spacing:0.06em;text-transform:uppercase;color:#52525b;">LongMuch</p>',
    `<h1 style="margin:0 0 6px 0;font-size:22px;line-height:1.25;font-weight:700;color:#09090b;">${escapeHtml(WEEKLY_EMAIL_HEADING)}</h1>`,
    paragraphHtml(
      `<strong>${safeTicker}</strong> &middot; ${safeCompany} &middot; Snapshot as of ${safePriceAsOf}`,
      "0 0 4px 0",
    ),
    sectionHeadingHtml("Price is what I pay"),
    paragraphHtml(
      `Today, a share of ${safeCompany} costs <strong>${safePrice}</strong> (as of ${safePriceAsOf}). To judge that price, I look at <strong>owner earnings yield</strong>: how much cash the business earns for each dollar I hand over, and how long it takes to pay back.`,
    ),
    sectionHeadingHtml("What am I actually buying?"),
    paragraphHtml(`<strong>${safeCompany} (${safeTicker})</strong>`, "0 0 4px 0"),
    paragraphHtml(
      `<strong>Industry:</strong> ${industryLine} (${escapeHtml(schemeLabel)})`,
    ),
    sectionHeadingHtml(`How much is a dollar of ${ticker} worth?`),
    paragraphHtml(
      `I compare ${safeCompany}'s Owner Earnings yield to the 30-year U.S. Treasury yield as of ${safeTreasuryAsOf}.`,
    ),
    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="width:100%;border-collapse:collapse;border:1px solid #e4e4e7;margin:10px 0 12px 0;">',
    "<tr>",
    tableHeaderHtml("Measure", "left"),
    tableHeaderHtml("Annual yield", "right"),
    tableHeaderHtml("Payback (yrs)", "right"),
    tableHeaderHtml("Basis", "left"),
    "</tr>",
    "<tr>",
    tableCellHtml("30-year Treasury yield"),
    tableCellHtml(escapeHtml(treasuryPct), { align: "right" }),
    tableCellHtml(escapeHtml(treasuryYears), { align: "right" }),
    tableCellHtml(`As of ${safeTreasuryAsOf}`),
    "</tr>",
    "<tr>",
    tableCellHtml(`${safeTicker} owner earnings (latest)`),
    tableCellHtml(escapeHtml(latestYield), { align: "right" }),
    tableCellHtml(escapeHtml(latestPayback), { align: "right" }),
    tableCellHtml(escapeHtml(latestFyLabel)),
    "</tr>",
    "<tr>",
    tableCellHtml(`${safeTicker} owner earnings (conservative)`),
    tableCellHtml(escapeHtml(consYield), { align: "right", bold: true }),
    tableCellHtml(escapeHtml(consPayback), { align: "right", bold: true }),
    tableCellHtml(safeConsBasis, { bold: true }),
    "</tr>",
    "<tr>",
    tableCellHtml(`${safeTicker} owner earnings (avg)`),
    tableCellHtml(escapeHtml(avgYield), { align: "right" }),
    tableCellHtml(escapeHtml(avgPayback), { align: "right" }),
    tableCellHtml("Up to 5 fiscal years"),
    "</tr>",
    "</table>",
    paragraphHtml(
      `<strong>In the 30-year Treasury:</strong> $1 pays <strong>${escapeHtml(treasuryCents)} cents</strong> a year (as of ${safeTreasuryAsOf}).<br><strong>In ${safeCompany} at ${safePrice}:</strong> $1 buys <strong>${escapeHtml(consCents)} cents</strong> of owner earnings a year on the ${safeConsBasis} basis (about <strong>${escapeHtml(consOePerShare)}</strong> per share), or a <strong>${escapeHtml(consPayback)}-year</strong> payback at a flat pace.<br><strong>The gap:</strong> ${spreadLine}`,
    ),
    sectionHeadingHtml(
      report.peers.rows.filter((r) => !r.current).length > 0
        ? `How does ${ticker} stack up against its top ${report.peers.rows.filter((r) => !r.current).length} peers?`
        : `How does ${ticker} stack up?`,
    ),
    paragraphHtml(
      `Comparison in ${escapeHtml(report.peers.subIndustry ?? sector ?? "the snapshot")}, using conservative owner earnings yield:`,
    ),
    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="width:100%;border-collapse:collapse;border:1px solid #e4e4e7;margin:10px 0 12px 0;">',
    "<tr>",
    tableHeaderHtml("Ticker", "left"),
    tableHeaderHtml("Company", "left"),
    tableHeaderHtml("Price", "right"),
    tableHeaderHtml("Owner Earnings yield", "right"),
    tableHeaderHtml("Basis", "left"),
    tableHeaderHtml("Payback", "right"),
    tableHeaderHtml("Debt/Equity", "right"),
    "</tr>",
    peerRowsHtml,
    "</table>",
    sectionHeadingHtml(
      "Year-end market price vs. Owner Earnings per share valuation",
    ),
    paragraphHtml(
      `Here is ${safeCompany}'s snapshot Treasury-implied value (<code>Owner Earnings / 30 Year Treasury per Share</code>) compared to fiscal year-end price. Open the full multi-year table on <a href="${safeTickerUrl}" style="color:#09090b;text-decoration:underline;">longmuch.com/${safeTicker}</a>.`,
    ),
    '<table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="width:100%;border-collapse:collapse;border:1px solid #e4e4e7;margin:10px 0 12px 0;">',
    "<tr>",
    tableHeaderHtml("FY", "left"),
    tableHeaderHtml("Owner Earnings / share", "right"),
    tableHeaderHtml("30-year Treasury yield", "right"),
    tableHeaderHtml("Implied value", "right"),
    tableHeaderHtml("Year-end price", "right"),
    tableHeaderHtml("Diff", "right"),
    "</tr>",
    historyRowsHtml,
    "</table>",
    sectionHeadingHtml("Value is what I get"),
    paragraphHtml(
      `<strong>What I pay today:</strong> ${safePrice} buys <strong>${escapeHtml(consCents)} cents</strong> of annual owner earnings per dollar (${safeConsBasis}), a <strong>${escapeHtml(consPayback)}-year</strong> wait at a flat pace.<br><strong>Balance sheet:</strong> ${safeTicker} qualifies with ${escapeHtml(debtSummary)}.${basisNote}<br><strong>One line to carry away:</strong> At ${safePrice}, I am checking whether ${safeTicker}'s cash earnings per share hold up over time.`,
    ),
    `<p style="margin:18px 0 12px 0;"><a href="${safeTickerUrl}" style="display:inline-block;padding:11px 18px;background-color:#09090b;color:#fafafa;text-decoration:none;font-size:14px;font-weight:600;border-radius:6px;">Check the full numbers: longmuch.com/${safeTicker}</a></p>`,
    `<p style="margin:0;font-size:12px;line-height:1.5;color:#52525b;">Selection rule: ${escapeHtml(WELCOME_DEBT_NOTE)}</p>`,
    "</td>",
    "</tr>",
    "<tr>",
    '<td style="padding:16px 24px 22px 24px;border-top:1px solid #e4e4e7;">',
    `<p style="margin:0;font-size:12px;line-height:1.5;color:#52525b;">LongMuch sends one email a week. <a href="${RESEND_UNSUBSCRIBE_URL}" style="color:#52525b;text-decoration:underline;">Unsubscribe</a></p>`,
    "</td>",
    "</tr>",
    "</table>",
    "</td>",
    "</tr>",
    "</table>",
    "</body>",
    "</html>",
  ].join("");
}

function renderReportEmailText(report: TickerReport): string {
  const ticker = report.price.ticker;
  const companyName = report.price.companyName ?? ticker;
  const price = formatMoney(report.price.price);
  const priceAsOf = report.price.priceAsOf ?? "—";
  const treasuryAsOf = report.dollar.treasuryAsOf ?? priceAsOf;
  const treasuryPct = formatRatePct(report.dollar.treasuryPct);
  const treasuryYears = formatYears(report.dollar.treasuryYears);
  const latestYield = formatYieldPct(report.dollar.latestYield);
  const latestPayback = formatYears(report.dollar.latestPaybackYears);
  const avgYield = formatYieldPct(report.dollar.avgYield);
  const avgPayback = formatYears(report.dollar.avgPaybackYears);
  const consYield = formatYieldPct(report.dollar.conservativeYield);
  const consPayback = formatYears(report.dollar.conservativePaybackYears);
  const consBasis = report.dollar.conservativeBasis ?? "conservative";
  const consCents = formatCents(report.dollar.conservativeCentsPerDollar);
  const consOePerShare = formatMoney(report.dollar.conservativeOePerShare);
  const treasuryCents = formatCents(report.dollar.treasuryCentsPerDollar);
  const tickerUrl = report.value.url;
  const sector = report.business.classification?.sector ?? "—";
  const subIndustry = report.business.classification?.industry ?? "—";
  const schemeLabel = report.business.classification?.schemeLabel ?? "GICS";
  const latestFyLabel = report.dollar.latestFiscalYear
    ? `FY${report.dollar.latestFiscalYear} 10-K`
    : "Latest 10-K";

  const peerLines = report.peers.rows.map(
    (peer) =>
      `- ${peer.ticker} (${peer.name ?? "—"}): ${formatMoney(peer.price)} | Owner Earnings yield ${formatYieldPct(peer.oeYieldCons)} (${peer.oeYieldBasis ?? "—"}) | Payback ${formatYears(peer.paybackCons)} years | Debt/Equity ${formatDebtCell(peer)}`,
  );

  const historyLines =
    report.history.rows.length > 0
      ? report.history.rows.map(
          (item) =>
            `- ${item.year}: Owner Earnings / share ${item.oePerShareDisplay ?? formatMoney(item.oePerShare)} | 30-year Treasury yield ${item.treasuryDisplay ?? formatRatePct(item.treasuryPct)} | Implied value ${item.impliedValueDisplay ?? formatMoney(item.impliedValuePerShare)}`,
        )
      : [`- Multi-year 10-K history is available at ${tickerUrl}.`];

  return [
    WEEKLY_EMAIL_HEADING,
    `${ticker} - ${companyName} (snapshot as of ${priceAsOf})`,
    "",
    "Price is what I pay",
    `Today, a share of ${companyName} costs ${price} (as of ${priceAsOf}).`,
    "Owner earnings yield turns a stock price back into an annual cash return per dollar.",
    "",
    "What am I actually buying?",
    `${companyName} (${ticker})`,
    `Industry: ${sector}, ${subIndustry} (${schemeLabel})`,
    "",
    `How much is a dollar of ${ticker} worth?`,
    `30-year Treasury yield as of ${treasuryAsOf}: ${treasuryPct} (${treasuryYears} years payback, ${treasuryCents} cents per $1)`,
    `${ticker} owner earnings (latest, ${latestFyLabel}): ${latestYield} (${latestPayback} yrs payback)`,
    `${ticker} owner earnings (conservative, ${consBasis}): ${consYield} (${consPayback} yrs payback, ${consCents} cents per $1, ${consOePerShare}/sh)`,
    `${ticker} owner earnings (avg): ${avgYield} (${avgPayback} yrs payback)`,
    "",
    report.peers.rows.filter((r) => !r.current).length > 0
      ? `How does ${ticker} stack up against its top ${report.peers.rows.filter((r) => !r.current).length} peers?`
      : `How does ${ticker} stack up?`,
    ...peerLines,
    "",
    "Year-end market price vs. Owner Earnings per share valuation",
    ...historyLines,
    "",
    "Value is what I get",
    `At ${price}, $1 buys ${consCents} cents of annual owner earnings (${consBasis}), or a ${consPayback}-year payback at a flat pace.`,
    `Check the full numbers: ${tickerUrl}`,
    "",
    WELCOME_DEBT_NOTE,
    "LongMuch sends one email a week.",
    `Unsubscribe: ${RESEND_UNSUBSCRIBE_URL}`,
  ].join("\n");
}

export function buildWeeklyEmail(
  row: SectorRow,
  snapshotMeta?: WeeklySnapshotMeta,
): WelcomeEmailContent {
  const analysis = buildAnalysisFromSectorRow(row, snapshotMeta);
  const report = buildTickerReport(analysis);
  return {
    html: renderReportEmailHtml(report),
    text: renderReportEmailText(report),
  };
}

function isAuthorized(authHeader: string, cronSecret: string): boolean {
  if (!cronSecret) {
    return false;
  }
  const actual = Buffer.from(authHeader, "utf8");
  const expected = Buffer.from(`Bearer ${cronSecret}`, "utf8");
  if (actual.byteLength !== expected.byteLength) {
    return false;
  }
  return timingSafeEqual(actual, expected);
}

function requestErrorStatus(signal: AbortSignal): "timeout" | "network" {
  return signal.aborted ? "timeout" : "network";
}

type BroadcastListResult =
  | { ok: true; exists: boolean }
  | { ok: false };

async function checkBroadcastExists(
  broadcastName: string,
  apiKey: string,
  fetchFn: typeof fetch,
  timeoutMs: number,
  logError: (message: string) => void,
): Promise<BroadcastListResult> {
  let cursor: string | null = null;

  for (let page = 0; page < MAX_BROADCAST_LIST_PAGES; page += 1) {
    const query = cursor
      ? `limit=100&after=${encodeURIComponent(cursor)}`
      : "limit=100";
    const signal = AbortSignal.timeout(timeoutMs);

    let response: Response;
    try {
      response = await fetchFn(`${RESEND_BROADCASTS_URL}?${query}`, {
        method: "GET",
        headers: {
          Authorization: `Bearer ${apiKey}`,
        },
        signal,
      });
    } catch {
      logError(`weekly: resend list error status=${requestErrorStatus(signal)}`);
      return { ok: false };
    }

    if (!response.ok) {
      logError(`weekly: resend list error status=${response.status}`);
      return { ok: false };
    }

    let payload: unknown;
    try {
      payload = await response.json();
    } catch {
      logError("weekly: resend list error status=invalid_json");
      return { ok: false };
    }

    if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
      logError("weekly: resend list error status=invalid_payload");
      return { ok: false };
    }

    const record = payload as Record<string, unknown>;
    if (!Array.isArray(record.data)) {
      logError("weekly: resend list error status=invalid_payload");
      return { ok: false };
    }

    for (const item of record.data) {
      if (
        item &&
        typeof item === "object" &&
        !Array.isArray(item) &&
        (item as Record<string, unknown>).name === broadcastName
      ) {
        return { ok: true, exists: true };
      }
    }

    if (record.has_more !== true || record.data.length === 0) {
      return { ok: true, exists: false };
    }

    const lastItem = record.data[record.data.length - 1];
    const lastId =
      lastItem && typeof lastItem === "object" && !Array.isArray(lastItem)
        ? (lastItem as Record<string, unknown>).id
        : null;
    if (typeof lastId !== "string" || !lastId.trim()) {
      return { ok: true, exists: false };
    }
    cursor = lastId.trim();
  }

  return { ok: true, exists: false };
}

type CreateBroadcastResult =
  | { ok: true; id: string }
  | { ok: false };

async function createBroadcast(
  params: {
    name: string;
    segmentId: string;
    email: WelcomeEmailContent;
  },
  apiKey: string,
  fetchFn: typeof fetch,
  timeoutMs: number,
  logError: (message: string) => void,
): Promise<CreateBroadcastResult> {
  const signal = AbortSignal.timeout(timeoutMs);

  let response: Response;
  try {
    response = await fetchFn(RESEND_BROADCASTS_URL, {
      method: "POST",
      headers: {
        Authorization: `Bearer ${apiKey}`,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({
        name: params.name,
        segment_id: params.segmentId,
        from: WEEKLY_EMAIL_FROM,
        subject: WEEKLY_EMAIL_SUBJECT,
        html: params.email.html,
        text: params.email.text,
      }),
      signal,
    });
  } catch {
    logError(`weekly: resend create error status=${requestErrorStatus(signal)}`);
    return { ok: false };
  }

  if (!response.ok) {
    logError(`weekly: resend create error status=${response.status}`);
    return { ok: false };
  }

  let payload: unknown;
  try {
    payload = await response.json();
  } catch {
    logError("weekly: resend create error status=invalid_json");
    return { ok: false };
  }

  const id =
    payload && typeof payload === "object" && !Array.isArray(payload)
      ? (payload as Record<string, unknown>).id
      : null;
  if (typeof id !== "string" || !id.trim()) {
    logError("weekly: resend create error status=missing_id");
    return { ok: false };
  }

  return { ok: true, id: id.trim() };
}

async function sendBroadcast(
  broadcastId: string,
  apiKey: string,
  fetchFn: typeof fetch,
  timeoutMs: number,
  logError: (message: string) => void,
): Promise<boolean> {
  const signal = AbortSignal.timeout(timeoutMs);

  let response: Response;
  try {
    response = await fetchFn(
      `${RESEND_BROADCASTS_URL}/${encodeURIComponent(broadcastId)}/send`,
      {
        method: "POST",
        headers: {
          Authorization: `Bearer ${apiKey}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({}),
        signal,
      },
    );
  } catch {
    logError(`weekly: resend send error status=${requestErrorStatus(signal)}`);
    return false;
  }

  if (!response.ok) {
    logError(`weekly: resend send error status=${response.status}`);
    return false;
  }

  return true;
}

export async function handleWeeklyBroadcastRequest(
  request: Request,
  deps: WeeklyBroadcastDeps = {},
): Promise<Response> {
  const env = deps.env ?? process.env;
  const cronSecret = env.CRON_SECRET?.trim() ?? "";
  const authHeader = request.headers.get("authorization") ?? "";

  if (!isAuthorized(authHeader, cronSecret)) {
    return Response.json({ error: "Unauthorized" }, { status: 401 });
  }

  const rawSegment = new URL(request.url).searchParams.get("segment");
  if (rawSegment !== null && rawSegment !== "" && rawSegment !== "test") {
    return Response.json({ error: "Invalid segment." }, { status: 400 });
  }
  const isTest = rawSegment === "test";

  const log = deps.log ?? console.log;
  const logError = deps.logError ?? console.error;
  const apiKey = env.RESEND_API_KEY?.trim() ?? "";
  const segmentId = (
    isTest ? env.RESEND_TEST_SEGMENT_ID : env.RESEND_SEGMENT_ID
  )?.trim() ?? "";

  if (!apiKey || !segmentId) {
    logError("weekly: missing Resend server config");
    return Response.json(
      { error: "Missing Resend server configuration." },
      { status: 502 },
    );
  }

  let rawSnapshot: unknown = null;
  if (deps.loadSnapshot) {
    try {
      rawSnapshot = await deps.loadSnapshot();
    } catch {
      rawSnapshot = null;
    }
  }

  const snap = parseSectorSnapshot(rawSnapshot);
  const pick = pickTopNoDebtRow(rawSnapshot);
  if (!pick) {
    log("weekly: skipped: no pick");
    return Response.json({ ok: true, skipped: "no pick" }, { status: 200 });
  }

  const currentNow = (deps.now ?? (() => new Date()))();
  const expectedFriday = isoWeekFridayUtc(currentNow);
  const snapshotPriceAsOf = snap?.priceAsOf?.trim() || pick.price_as_of?.trim() || "";
  if (snapshotPriceAsOf !== expectedFriday) {
    log(`weekly: stale snapshot price_as_of=${snapshotPriceAsOf || "unknown"}`);
  }

  const broadcastName = buildWeeklyBroadcastName(currentNow, isTest);
  const fetchFn = deps.fetchFn ?? fetch;
  const timeoutMs = deps.timeoutMs ?? WEEKLY_TIMEOUT_MS;

  const listResult = await checkBroadcastExists(
    broadcastName,
    apiKey,
    fetchFn,
    timeoutMs,
    logError,
  );
  if (!listResult.ok) {
    return Response.json(
      { error: "Failed to list Resend broadcasts." },
      { status: 502 },
    );
  }
  if (listResult.exists) {
    log(`weekly: skipped: already sent name=${broadcastName}`);
    return Response.json(
      { ok: true, skipped: "already sent", name: broadcastName },
      { status: 200 },
    );
  }

  const peerGroup = snap
    ? groupForTicker(snap.rows, pick.ticker, pick.sub_industry, pick.sector)
    : null;
  const email = buildWeeklyEmail(pick, {
    priceAsOf: snapshotPriceAsOf || null,
    treasuryAsOf: snapshotPriceAsOf || null,
    peers: peerGroup?.rows ?? [],
  });
  const createResult = await createBroadcast(
    { name: broadcastName, segmentId, email },
    apiKey,
    fetchFn,
    timeoutMs,
    logError,
  );
  if (!createResult.ok) {
    return Response.json(
      { error: "Failed to create Resend broadcast." },
      { status: 502 },
    );
  }

  const sent = await sendBroadcast(
    createResult.id,
    apiKey,
    fetchFn,
    timeoutMs,
    logError,
  );
  if (!sent) {
    return Response.json(
      { error: "Failed to send Resend broadcast." },
      { status: 502 },
    );
  }

  return Response.json(
    {
      ok: true,
      sent: true,
      id: createResult.id,
      name: broadcastName,
      ticker: pick.ticker,
    },
    { status: 200 },
  );
}
