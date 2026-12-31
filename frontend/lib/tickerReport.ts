import type { Analysis, MetricRow } from "./analysis.ts";
import { classificationSchemeLabel } from "./classificationLabel.ts";
import { COMPANY_BLURBS } from "./companyBlurbs.ts";
import { paybackSentence } from "./paybackCopy.ts";
import type { PeersBlock, PeerRow } from "./peersCopy.ts";
import { sectorSlug, type DebtState } from "./sectorTable.ts";
import {
  conservativeOeYield,
  oeTrend,
  type OeTrendResult,
} from "./tickerSummary.ts";

export type TickerReportOptions = {
  blurb?: string | null;
  fiscalYearEndPrices?: Record<string, number | null>;
};

export type TickerReportPrice = {
  ticker: string;
  companyName: string | null;
  price: number | null;
  priceAsOf: string | null;
};

export type TickerReportClassification = {
  scheme: "gics" | "icb" | "sic";
  schemeLabel: string | null;
  sector: string | null;
  industry: string | null;
  sic: number | null;
  sicDescription: string | null;
};

export type TickerReportBusiness = {
  ticker: string;
  companyName: string | null;
  classification: TickerReportClassification | null;
  sectorSlug: string | null;
  blurb: string | null;
};

export type TickerReportDollar = {
  treasuryPct: number | null;
  treasuryAsOf: string | null;
  treasuryYears: number | null;
  treasuryCentsPerDollar: number | null;
  latestYield: number | null;
  latestPaybackYears: number | null;
  latestFiscalYear: string | null;
  avgYield: number | null;
  avgPaybackYears: number | null;
  avgYears: number | null;
  conservativeYield: number | null;
  conservativeBasis: string | null;
  conservativePaybackYears: number | null;
  conservativeOePerShare: number | null;
  conservativeCentsPerDollar: number | null;
  spreadCentsPerDollar: number | null;
  paysBack: boolean | null;
  paybackSummary: string | null;
};

export type TickerReportPeerRow = {
  ticker: string;
  name: string | null;
  price: number | null;
  oeYieldCons: number | null;
  oeYieldBasis: string | null;
  paybackCons: number | null;
  paybackBasis: string | null;
  debtToEquity: number | null;
  debtState: DebtState;
  current: boolean;
  missing: string | null;
};

export type TickerReportPeers = {
  basis: PeersBlock["basis"] | null;
  group: string | null;
  subIndustry: string | null;
  peersAsOf: string | null;
  total: number;
  rows: TickerReportPeerRow[];
};

export type TickerReportHistoryRow = {
  year: string;
  oePerShare: number | null;
  oePerShareDisplay: string | null;
  treasuryPct: number | null;
  treasuryDisplay: string | null;
  impliedValuePerShare: number | null;
  impliedValueDisplay: string | null;
  fiscalYearEndPrice: number | null;
  pctDiff: number | null;
};

export type TickerReportHistory = {
  firstYear: string | null;
  lastYear: string | null;
  rows: TickerReportHistoryRow[];
};

export type TickerReportValue = {
  oeTrend: OeTrendResult | null;
  sharesOutstandingLatest: number | null;
  sharesOutstandingLatestDisplay: string | null;
  sharesOutstandingFirst: number | null;
  sharesOutstandingFirstDisplay: string | null;
  debtPerShareLatest: number | null;
  debtPerShareLatestDisplay: string | null;
  oeNote: string | null;
  oeBasisNote: string | null;
  url: string;
};

export type TickerReport = {
  price: TickerReportPrice;
  business: TickerReportBusiness;
  dollar: TickerReportDollar;
  peers: TickerReportPeers;
  history: TickerReportHistory;
  value: TickerReportValue;
};

const MAX_PEERS = 5;

export function getCompanyBlurb(ticker: string): string | null {
  const key = ticker.trim().toUpperCase();
  if (!key) return null;
  const entry = Object.prototype.hasOwnProperty.call(COMPANY_BLURBS, key)
    ? COMPANY_BLURBS[key]
    : undefined;
  return entry?.trim() || null;
}

function finiteOrNull(value: number | null | undefined): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function findRow(rows: MetricRow[], metric: string): MetricRow | undefined {
  return rows.find((r) => r.metric === metric);
}

function rawCell(row: MetricRow | undefined, year: string | null): number | null {
  if (!row || !year) return null;
  return finiteOrNull(row.raw?.[year]);
}

function displayCell(row: MetricRow | undefined, year: string | null): string | null {
  if (!row || !year) return null;
  const val = row.values[year];
  return typeof val === "string" && val.trim() ? val.trim() : null;
}

function mapPeerRow(
  row: PeerRow,
  live: {
    price: number | null;
    hasLivePayback: boolean;
    conservativeYield: number | null;
    conservativeBasis: string | null;
    conservativePaybackYears: number | null;
  },
): TickerReportPeerRow {
  const isCurrent = row.current === true;
  let rowPrice = finiteOrNull(row.price);
  let oeYieldCons = finiteOrNull(row.oe_yield_cons ?? row.oe_yield);
  let oeYieldBasis = row.oe_yield_basis ?? null;
  let paybackCons = finiteOrNull(row.payback_cons ?? row.payback_years);
  let paybackBasis = row.payback_basis ?? null;

  if (isCurrent && live.price !== null) {
    rowPrice = live.price;
    if (live.hasLivePayback) {
      oeYieldCons = live.conservativeYield;
      oeYieldBasis =
        live.conservativeYield !== null ? live.conservativeBasis : null;
      paybackCons = live.conservativePaybackYears;
      paybackBasis =
        live.conservativePaybackYears !== null ? live.conservativeBasis : null;
    } else {
      oeYieldCons = null;
      oeYieldBasis = null;
      paybackCons = null;
      paybackBasis = null;
    }
  }

  return {
    ticker: row.ticker,
    name: row.name,
    price: rowPrice,
    oeYieldCons,
    oeYieldBasis,
    paybackCons,
    paybackBasis,
    debtToEquity: finiteOrNull(row.debt_to_equity),
    debtState: row.debt_state,
    current: isCurrent,
    missing: row.missing ?? null,
  };
}

export function peersSnapshotNote(
  report: Pick<TickerReport, "price" | "peers">,
): string | null {
  const { price, peers } = report;
  if (!peers.peersAsOf || peers.rows.length === 0) return null;
  if (price.price === null) {
    return `Snapshot values as of ${peers.peersAsOf}.`;
  }
  const hasPeers = peers.rows.some((row) => !row.current);
  if (!hasPeers) return null;
  if (price.priceAsOf === peers.peersAsOf) return null;
  const hasCurrent = peers.rows.some((row) => row.current);
  if (!hasCurrent) {
    return `Peer rows use the ${peers.peersAsOf} snapshot.`;
  }
  const closeLabel = price.priceAsOf
    ? `the ${price.priceAsOf} close`
    : "the latest close";
  return `${price.ticker} uses ${closeLabel}. Peer rows use the ${peers.peersAsOf} snapshot.`;
}

export function buildTickerReport(
  analysis: Analysis,
  options?: TickerReportOptions,
): TickerReport {
  const ticker = analysis.ticker.toUpperCase();
  const companyName = analysis.company_name?.trim() || null;
  const sortedYears = [...analysis.years].sort((a, b) => Number(a) - Number(b));
  const firstYear = sortedYears[0] ?? null;
  const lastYear = sortedYears[sortedYears.length - 1] ?? null;

  const payback = analysis.payback ?? null;
  const price = finiteOrNull(payback?.price ?? analysis.previous_close);
  const priceAsOf = analysis.previous_close_as_of?.trim() || null;

  const cls = analysis.classification ?? null;
  const businessClassification: TickerReportClassification | null = cls
    ? {
        scheme: cls.scheme,
        schemeLabel: classificationSchemeLabel(cls),
        sector: cls.sector ?? null,
        industry: cls.industry ?? null,
        sic: finiteOrNull(cls.sic),
        sicDescription: cls.sic_description ?? null,
      }
    : null;
  const slug =
    cls?.scheme === "gics" && cls.sector?.trim()
      ? sectorSlug(cls.sector.trim())
      : null;

  const treasuryPct = finiteOrNull(analysis.treasury_dgs30_pct);
  const treasuryAsOf = analysis.treasury_dgs30_as_of?.trim() || null;
  const treasuryYears =
    finiteOrNull(payback?.treasury_years) ??
    (treasuryPct !== null && treasuryPct > 0 ? 100 / treasuryPct : null);
  const treasuryCentsPerDollar = treasuryPct;

  const canDivideByPrice = payback !== null && payback.price > 0;
  const latestOe = finiteOrNull(payback?.oe_per_share_latest);
  const avgOe = finiteOrNull(payback?.oe_per_share_5y_avg);
  const latestYield =
    canDivideByPrice && latestOe !== null ? latestOe / payback.price : null;
  const avgYield =
    canDivideByPrice && avgOe !== null ? avgOe / payback.price : null;

  const cons = conservativeOeYield(payback);
  const conservativeYield = cons ? cons.yield : null;
  const conservativeBasis = payback?.conservative_basis ?? cons?.label ?? null;
  const conservativePaybackYears =
    finiteOrNull(payback?.years_conservative) ??
    (conservativeBasis === "latest"
      ? finiteOrNull(payback?.years_at_latest)
      : finiteOrNull(payback?.years_at_5y_avg));
  const conservativeOePerShare =
    conservativeBasis === "latest" ? latestOe : (avgOe ?? latestOe);
  const conservativeCentsPerDollar =
    conservativeYield !== null ? conservativeYield * 100 : null;
  const spreadCentsPerDollar =
    conservativeCentsPerDollar !== null && treasuryCentsPerDollar !== null
      ? conservativeCentsPerDollar - treasuryCentsPerDollar
      : null;

  const peersBlock = analysis.peers ?? null;
  const rawPeerRows = peersBlock?.rows ?? [];
  const currentPeerRow = rawPeerRows.find((r) => r.current);
  const otherPeerRows = rawPeerRows.filter((r) => !r.current).slice(0, MAX_PEERS);
  const selectedPeerRows = currentPeerRow
    ? [currentPeerRow, ...otherPeerRows]
    : otherPeerRows;
  const otherPeerDates = otherPeerRows
    .map((row) => row.price_as_of?.trim() || null)
    .filter((d): d is string => d !== null);
  const currentSnapshotDate = currentPeerRow?.price_as_of?.trim() || null;
  const peersAsOf =
    otherPeerDates.length > 0
      ? otherPeerDates.reduce((latest, date) => (date > latest ? date : latest))
      : price === null
        ? currentSnapshotDate
        : null;

  const oeRow = findRow(analysis.rows, "Owner Earnings per Share");
  const treasuryRow = findRow(analysis.rows, "30 Year Treasury (DGS30)");
  const impliedRow = findRow(
    analysis.rows,
    "Owner Earnings / 30 Year Treasury per Share",
  );
  const priceMap = options?.fiscalYearEndPrices;

  const historyRows: TickerReportHistoryRow[] = sortedYears.map((year) => {
    const impliedValuePerShare = rawCell(impliedRow, year);
    const fiscalYearEndPrice = finiteOrNull(priceMap?.[year]);
    const pctDiff =
      fiscalYearEndPrice !== null &&
      impliedValuePerShare !== null &&
      impliedValuePerShare > 0
        ? (fiscalYearEndPrice - impliedValuePerShare) / impliedValuePerShare
        : null;
    return {
      year,
      oePerShare: rawCell(oeRow, year),
      oePerShareDisplay: displayCell(oeRow, year),
      treasuryPct: rawCell(treasuryRow, year),
      treasuryDisplay: displayCell(treasuryRow, year),
      impliedValuePerShare,
      impliedValueDisplay: displayCell(impliedRow, year),
      fiscalYearEndPrice,
      pctDiff,
    };
  });

  const sharesRow = findRow(analysis.rows, "Shares Outstanding");
  const debtRow = findRow(analysis.rows, "Debt per Share");

  return {
    price: {
      ticker,
      companyName,
      price,
      priceAsOf,
    },
    business: {
      ticker,
      companyName,
      classification: businessClassification,
      sectorSlug: slug,
      blurb: options?.blurb?.trim() || getCompanyBlurb(ticker),
    },
    dollar: {
      treasuryPct,
      treasuryAsOf,
      treasuryYears,
      treasuryCentsPerDollar,
      latestYield,
      latestPaybackYears: finiteOrNull(payback?.years_at_latest),
      latestFiscalYear: lastYear,
      avgYield,
      avgPaybackYears: finiteOrNull(payback?.years_at_5y_avg),
      avgYears: finiteOrNull(payback?.oe_avg_years),
      conservativeYield,
      conservativeBasis,
      conservativePaybackYears,
      conservativeOePerShare,
      conservativeCentsPerDollar,
      spreadCentsPerDollar,
      paysBack: payback ? payback.pays_back : null,
      paybackSummary: paybackSentence(ticker, payback),
    },
    peers: {
      basis: peersBlock?.basis ?? null,
      group: peersBlock?.group ?? null,
      subIndustry: peersBlock?.sub_industry ?? null,
      peersAsOf,
      total: peersBlock?.total ?? 0,
      rows: selectedPeerRows.map((row) =>
        mapPeerRow(row, {
          price,
          hasLivePayback: payback !== null,
          conservativeYield,
          conservativeBasis,
          conservativePaybackYears,
        }),
      ),
    },
    history: {
      firstYear,
      lastYear,
      rows: historyRows,
    },
    value: {
      oeTrend: oeTrend(analysis.years, analysis.rows),
      sharesOutstandingLatest: rawCell(sharesRow, lastYear),
      sharesOutstandingLatestDisplay: displayCell(sharesRow, lastYear),
      sharesOutstandingFirst: rawCell(sharesRow, firstYear),
      sharesOutstandingFirstDisplay: displayCell(sharesRow, firstYear),
      debtPerShareLatest: rawCell(debtRow, lastYear),
      debtPerShareLatestDisplay: displayCell(debtRow, lastYear),
      oeNote: currentPeerRow?.oe_note?.trim() || null,
      oeBasisNote:
        analysis.oe_basis_note?.trim() ||
        currentPeerRow?.oe_basis_note?.trim() ||
        null,
      url: `https://longmuch.com/${ticker}`,
    },
  };
}
