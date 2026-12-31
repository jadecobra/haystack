import type { ClassificationBlock } from './classificationLabel.ts';
import type { LockedGroup as MetricGroup } from './locked-groups.ts';
import type { PaybackBlock } from './paybackCopy.ts';
import { parsePeerRow, type PeersBlock } from './peersCopy.ts';

export type MetricRow = {
  metric: string;
  values: Record<string, string>;
  raw?: Record<string, number | null>;
};

export type Analysis = {
  ticker: string;
  company_name?: string | null;
  years: string[];
  rows: MetricRow[];
  source?: string;
  status?: string;
  message?: string;
  error?: string;
  treasury_label?: string;
  treasury_dgs30_pct?: number | null;
  treasury_dgs30_as_of?: string | null;
  previous_close?: number | null;
  previous_close_as_of?: string | null;
  fiscal_year_end_prices?: Record<string, number> | null;
  groups?: MetricGroup[];
  cik?: string | null;
  payback?: PaybackBlock | null;
  oe_basis_note?: string | null;
  classification?: ClassificationBlock | null;
  peers?: PeersBlock | null;
};

export const PLACEHOLDER_YEARS = ['…', '…', '…', '…', '…'] as const;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value);
}

function parseMetricGroup(value: unknown): MetricGroup | null {
  if (!isRecord(value)) return null;
  const { id, title, labels } = value;
  if (typeof id !== 'string' || typeof title !== 'string') return null;
  if (!Array.isArray(labels) || !labels.every((label) => typeof label === 'string')) {
    return null;
  }
  return { id, title, labels };
}

function parsePeers(value: unknown): PeersBlock | null | undefined {
  if (value === undefined) return undefined;
  if (value === null) return null;
  if (!isRecord(value)) return undefined;
  const { basis, group, sub_industry, fallback, total, peers } = value;
  if (
    basis !== 'gics' &&
    basis !== 'sub_industry' &&
    basis !== 'industry_group' &&
    basis !== 'icb' &&
    basis !== 'icb_sector' &&
    basis !== 'sic' &&
    basis !== 'sic3'
  ) {
    return undefined;
  }
  if (typeof group !== 'string' || typeof sub_industry !== 'string') return undefined;
  if (typeof fallback !== 'boolean' || typeof total !== 'number' || !Array.isArray(peers)) {
    return undefined;
  }
  const items = peers
    .filter((p): p is Record<string, unknown> => isRecord(p) && typeof p.ticker === 'string')
    .map((p) => ({
      ticker: String(p.ticker),
      name: typeof p.name === 'string' ? p.name : null,
      revenue: typeof p.revenue === 'number' ? p.revenue : null,
      revenue_fy: typeof p.revenue_fy === 'number' ? p.revenue_fy : null,
    }));
  const sic = typeof value.sic === 'number' ? value.sic : null;
  const reason = typeof value.reason === 'string' ? value.reason : null;
  const rows = Array.isArray(value.rows)
    ? value.rows.map(parsePeerRow).filter((r): r is NonNullable<typeof r> => r !== null)
    : undefined;
  return { basis, group, sub_industry, fallback, total, peers: items, rows, sic, reason };
}

function parseClassification(value: unknown): ClassificationBlock | null | undefined {
  if (value === undefined) return undefined;
  if (value === null) return null;
  if (!isRecord(value)) return undefined;
  if (value.scheme !== 'gics' && value.scheme !== 'icb' && value.scheme !== 'sic') return undefined;
  const str = (field: unknown) => (typeof field === 'string' ? field : null);
  return {
    scheme: value.scheme,
    sector: str(value.sector),
    industry: str(value.industry),
    sic: typeof value.sic === 'number' ? value.sic : null,
    sic_description: str(value.sic_description),
    link: str(value.link),
  };
}

function optionalPaybackNumber(field: unknown): number | null | undefined {
  if (field === undefined) return undefined;
  if (field === null || typeof field === 'number') return field;
  return undefined;
}

function parsePayback(value: unknown): PaybackBlock | null | undefined {
  if (value === undefined) return undefined;
  if (value === null) return null;
  if (!isRecord(value) || typeof value.price !== 'number') return undefined;
  if (typeof value.pays_back !== 'boolean') return undefined;
  return {
    price: value.price,
    oe_per_share_latest: optionalPaybackNumber(value.oe_per_share_latest),
    oe_per_share_5y_avg: optionalPaybackNumber(value.oe_per_share_5y_avg),
    years_at_latest: optionalPaybackNumber(value.years_at_latest),
    years_at_5y_avg: optionalPaybackNumber(value.years_at_5y_avg),
    years_conservative: optionalPaybackNumber(value.years_conservative),
    conservative_basis:
      value.conservative_basis === undefined
        ? undefined
        : typeof value.conservative_basis === 'string'
          ? value.conservative_basis
          : null,
    oe_avg_years: optionalPaybackNumber(value.oe_avg_years),
    treasury_years: optionalPaybackNumber(value.treasury_years),
    pays_back: value.pays_back,
  };
}

function parseFiscalYearEndPrices(value: unknown): Record<string, number> | null | undefined {
  if (value === undefined) return undefined;
  if (value === null) return null;
  if (!isRecord(value)) return undefined;
  const prices: Record<string, number> = {};
  for (const [year, price] of Object.entries(value)) {
    if (typeof price === 'number' && Number.isFinite(price) && price > 0) {
      prices[year] = price;
    }
  }
  return Object.keys(prices).length > 0 ? prices : null;
}

export function parseAnalysis(value: unknown): Analysis | null {
  if (!isRecord(value)) return null;
  if (typeof value.ticker !== 'string') return null;
  if (!Array.isArray(value.years) || !value.years.every((y) => typeof y === 'string')) {
    return null;
  }
  if (!Array.isArray(value.rows)) return null;
  const rows: MetricRow[] = [];
  for (const row of value.rows) {
    if (!isRecord(row) || typeof row.metric !== 'string' || !isRecord(row.values)) {
      return null;
    }
    const values: Record<string, string> = {};
    for (const [key, cell] of Object.entries(row.values)) {
      if (typeof cell !== 'string') return null;
      values[key] = cell;
    }
    let raw: Record<string, number | null> | undefined;
    if (isRecord(row.raw)) {
      raw = {};
      for (const [key, cell] of Object.entries(row.raw)) {
        if (cell === null || (typeof cell === 'number' && Number.isFinite(cell))) {
          raw[key] = cell;
        }
      }
    }
    rows.push(raw ? { metric: row.metric, values, raw } : { metric: row.metric, values });
  }
  let groups: MetricGroup[] | undefined;
  if (Array.isArray(value.groups)) {
    groups = [];
    for (const group of value.groups) {
      const parsed = parseMetricGroup(group);
      if (!parsed) return null;
      groups.push(parsed);
    }
  }
  const optionalNumber = (field: unknown): number | null | undefined => {
    if (field === undefined) return undefined;
    if (field === null || typeof field === 'number') return field;
    return undefined;
  };
  const optionalString = (field: unknown): string | null | undefined => {
    if (field === undefined) return undefined;
    if (field === null || typeof field === 'string') return field;
    return undefined;
  };
  const payback = parsePayback(value.payback);
  const classification = parseClassification(value.classification);
  const peers = parsePeers(value.peers);

  return {
    ticker: value.ticker,
    company_name:
      typeof value.company_name === 'string' && value.company_name.trim()
        ? value.company_name.trim()
        : value.company_name === null
          ? null
          : undefined,
    years: value.years,
    rows,
    source: typeof value.source === 'string' ? value.source : undefined,
    status: typeof value.status === 'string' ? value.status : undefined,
    message: typeof value.message === 'string' ? value.message : undefined,
    error: typeof value.error === 'string' ? value.error : undefined,
    treasury_label:
      typeof value.treasury_label === 'string' ? value.treasury_label : undefined,
    treasury_dgs30_pct: optionalNumber(value.treasury_dgs30_pct),
    treasury_dgs30_as_of: optionalString(value.treasury_dgs30_as_of),
    previous_close: optionalNumber(value.previous_close),
    previous_close_as_of: optionalString(value.previous_close_as_of),
    fiscal_year_end_prices: parseFiscalYearEndPrices(value.fiscal_year_end_prices),
    groups,
    cik: optionalString(value.cik),
    payback,
    oe_basis_note: optionalString(value.oe_basis_note) ?? null,
    classification,
    peers,
  };
}
