'use client';

import Image from 'next/image';
import { Button, Card, DataTable, DisclosureButton, Input, PageShell, TextLink } from './components';
import {
  ANALYZE_TIMEOUT_MESSAGE,
  ANALYZE_TIMEOUT_MS,
  analyzeErrorMessage,
  parseAnalyzeBody,
  shouldRetryAnalyzeStatus,
} from './utils/analyze-error';
import { paybackSentence, type PaybackBlock } from '../lib/paybackCopy';
import { buildTickerSummary } from '../lib/tickerSummary';
import {
  classificationLabel,
  classificationSchemeLabel,
  type ClassificationBlock,
} from '../lib/classificationLabel';
import {
  parsePeerRow,
  peerRevenue,
  peersHeading,
  peersNote,
  peersMore,
  peersReason,
  peersWiden,
  type PeersBlock,
} from '../lib/peersCopy';
import {
  DEBT_CELL_INDEX,
  OE_YIELD_CELL_INDEX,
  PRICE_CELL_INDEX,
  SECTOR_TABLE_HEADERS,
  debtCell,
  parseSectorSnapshot,
  priceCell,
  sectorCells,
  sectorTableData,
  sortPeerRows,
  type PeerSortKey,
  type SectorSnapshot,
} from '../lib/sectorTable';
import { SectorTable } from './sector-table';
import { normalizeTickerSegment } from './utils/ticker';
import {
  createInitialAnalyzeFlowState,
  reduceAnalyzeFlow,
  type AnalyzeFlowEvent,
  type AnalyzeFlowState,
  type AnalyzeSkeleton,
} from '../lib/analyzeFlow';
import Link from 'next/link';
import { LOCKED_GROUPS, type LockedGroup as MetricGroup } from '../lib/locked-groups';
import { OPEN_SECTIONS_PARAM, openSectionsQuery, parseOpenSections } from '../lib/openSections';

import {
  startTransition,
  useCallback,
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from 'react';

type MetricRow = {
  metric: string;
  values: Record<string, string>;
  raw?: Record<string, number | null>;
};

type Analysis = {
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
  groups?: MetricGroup[];
  cik?: string | null;
  payback?: PaybackBlock | null;
  oe_basis_note?: string | null;
  classification?: ClassificationBlock | null;
  peers?: PeersBlock | null;
};

const WAIT_STATUS = 'Working…';

const PLACEHOLDER_YEARS = ['…', '…', '…', '…', '…'] as const;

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

function parseAnalysis(value: unknown): Analysis | null {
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
    groups,
    cik: optionalString(value.cik),
    payback,
    oe_basis_note: optionalString(value.oe_basis_note) ?? null,
    classification,
    peers,
  };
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

function buildTableRows(args: {
  groups: readonly MetricGroup[];
  years: string[];
  rows: MetricRow[] | null;
  treasuryLabel?: string;
  dgs30Line?: string | null;
  openGroups: ReadonlySet<string>;
}): Array<
  | { kind: 'group'; id: string; title: string; open: boolean }
  | { kind: 'data'; cells: ReactNode[] }
> {
  const { groups, years, rows, treasuryLabel, dgs30Line, openGroups } = args;
  const byMetric = rows ? new Map(rows.map((row) => [row.metric, row])) : null;
  const effectiveGroups =
    groups.length > 0
      ? groups
      : rows
        ? [{ id: 'all', title: '', labels: rows.map((r) => r.metric) }]
        : [];

  const tableRows: Array<
    | { kind: 'group'; id: string; title: string; open: boolean }
    | { kind: 'data'; cells: ReactNode[] }
  > = [];

  for (const group of effectiveGroups) {
    const open = !group.title || openGroups.has(group.id);
    if (group.title) {
      tableRows.push({ kind: 'group', id: group.id, title: group.title, open });
    }
    if (!open) continue;
    for (const label of group.labels) {
      const row = byMetric?.get(label);
      const metricLabel =
        treasuryLabel &&
        dgs30Line &&
        row &&
        row.metric === treasuryLabel ? (
          <>
            <div>{treasuryLabel}</div>
            <div
              className="text-xs text-zinc-500 font-normal mt-0.5 whitespace-normal"
              data-testid="dgs30-as-of"
            >
              {dgs30Line}
            </div>
          </>
        ) : (
          label
        );
      const yearCells = years.map((year) =>
        row ? (row.values[year] ?? '—') : '—',
      );
      tableRows.push({ kind: 'data', cells: [metricLabel, ...yearCells] });
    }
  }
  return tableRows;
}

function headingWithCompany(ticker: string, companyName?: string | null): string {
  const name = companyName?.trim();
  return name ? `${ticker} · ${name}` : ticker;
}

/** Sync address bar to /{TICKER} without a history entry or Next remount. */
function syncSharePath(symbol: string) {
  if (typeof window === 'undefined') return;
  const path = `/${symbol}`;
  // Exact path so /aapl normalizes to /AAPL in the address bar.
  if (window.location.pathname === path) return;
  window.history.replaceState(window.history.state, '', `${path}${window.location.search}`);
}

function syncOpenSectionsQuery(value: string | null) {
  const url = new URL(window.location.href);
  if (value === null) url.searchParams.delete(OPEN_SECTIONS_PARAM);
  else url.searchParams.set(OPEN_SECTIONS_PARAM, value);
  window.history.replaceState(window.history.state, '', url);
}

const PEERS_SECTION = 'peers';
const SECTOR_SECTION = 'sector';
const SECTION_IDS = [...LOCKED_GROUPS.map((group) => group.id), PEERS_SECTION, SECTOR_SECTION];

async function fetchSectorSnapshot(): Promise<SectorSnapshot | null> {
  for (const slug of ['sp1500-oe-yield', 'sp500-oe-yield']) {
    try {
      const response = await fetch(`/api/screen/${slug}`, { cache: 'no-store' });
      if (!response.ok) continue;
      const parsed = parseSectorSnapshot(await response.json());
      if (parsed && parsed.rows.length > 0) return parsed;
    } catch {
      continue;
    }
  }
  return null;
}

type AnalyzePageProps = {
  initialTicker?: string;
  initialOpenSections?: string | null;
  /** Server-rendered screen summary (#321); lands in the first HTML response. */
  seoSummary?: ReactNode;
};

export function AnalyzePage({ initialTicker, initialOpenSections, seoSummary }: AnalyzePageProps) {
  const seeded = initialTicker
    ? normalizeTickerSegment(initialTicker) ?? ''
    : '';
  const [ticker, setTicker] = useState(seeded);
  const flowRef = useRef<AnalyzeFlowState<Analysis>>(
    createInitialAnalyzeFlowState(),
  );
  const [flow, setFlow] = useState<AnalyzeFlowState<Analysis>>(
    createInitialAnalyzeFlowState,
  );
  const view = flow.view;

  const [peerSort, setPeerSort] = useState<PeerSortKey>('oe_yield');
  const [openSections, setOpenSections] = useState<ReadonlySet<string>>(() =>
    parseOpenSections(initialOpenSections, SECTION_IDS),
  );
  const applyOpenSections = (next: ReadonlySet<string>) => {
    setOpenSections(next);
    syncOpenSectionsQuery(openSectionsQuery(next, SECTION_IDS));
  };
  const toggleSection = (id: string) => {
    const next = new Set(openSections);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    applyOpenSections(next);
  };
  const [sectorSnap, setSectorSnap] = useState<SectorSnapshot | null>(null);
  const yearsCacheRef = useRef<string[]>([]);
  const analyzeAbortRef = useRef<AbortController | null>(null);
  const autoRanRef = useRef(false);
  const mountedRef = useRef(true);

  const dispatchFlow = useCallback(
    (
      event: AnalyzeFlowEvent<Analysis>,
    ): AnalyzeFlowState<Analysis> => {
      const next = reduceAnalyzeFlow(flowRef.current, event);
      flowRef.current = next;
      startTransition(() => {
        setFlow(next);
      });
      return next;
    },
    [],
  );

  const runAnalyze = useCallback(
    async (rawSymbol: string) => {
      const symbol = normalizeTickerSegment(rawSymbol);
      if (!symbol) return;

      setTicker(symbol);
      analyzeAbortRef.current?.abort();
      const startedAt = Date.now();
      const skeleton: AnalyzeSkeleton = {
        years:
          yearsCacheRef.current.length > 0
            ? yearsCacheRef.current
            : [...PLACEHOLDER_YEARS],
      };
      const started = dispatchFlow({
        type: 'start',
        ticker: symbol,
        startedAt,
        skeleton,
      });
      const requestId = started.requestId;

      const stillCurrent = () =>
        mountedRef.current && flowRef.current.requestId === requestId;

      while (stillCurrent()) {
        const controller = new AbortController();
        analyzeAbortRef.current = controller;
        const signal = AbortSignal.any([
          controller.signal,
          AbortSignal.timeout(ANALYZE_TIMEOUT_MS),
        ]);
        try {
          const response = await fetch(
            `/api/analyze/${encodeURIComponent(symbol)}`,
            { signal },
          );
          if (!stillCurrent()) return;
          const text = await response.text();
          if (!stillCurrent()) return;
          const parsedBody = parseAnalyzeBody(text);

          if (!parsedBody.ok) {
            const next = dispatchFlow({
              type: 'reply_transient',
              requestId,
              message: ANALYZE_TIMEOUT_MESSAGE,
            });
            if (next.view.kind === 'waiting') continue;
            return;
          }

          const raw = parsedBody.raw;
          if (!response.ok) {
            const message = analyzeErrorMessage({ raw, ticker: symbol });
            if (shouldRetryAnalyzeStatus(response.status)) {
              const next = dispatchFlow({
                type: 'reply_transient',
                requestId,
                message,
              });
              if (next.view.kind === 'waiting') continue;
              return;
            }
            dispatchFlow({ type: 'reply_product_error', requestId, message });
            return;
          }

          const result = parseAnalysis(raw);
          if (!result) {
            dispatchFlow({
              type: 'reply_product_error',
              requestId,
              message: 'Backend returned no metric table',
            });
            return;
          }
          const displayTicker = result.ticker.toUpperCase().trim() || symbol;
          const next = dispatchFlow({
            type: 'reply_ok',
            requestId,
            data: { ...result, ticker: displayTicker },
            fallbackMessage: 'Backend returned no metric table',
          });
          if (next.view.kind === 'ready') {
            yearsCacheRef.current = result.years;
            syncSharePath(displayTicker);
            if (result.classification?.scheme === 'gics') {
              void fetchSectorSnapshot().then((snap) => {
                if (snap && mountedRef.current) {
                  startTransition(() => setSectorSnap(snap));
                }
              });
            }
          }
          return;
        } catch (err) {
          if (!stillCurrent()) return;
          const aborted =
            controller.signal.aborted ||
            (err instanceof DOMException &&
              (err.name === 'AbortError' || err.name === 'TimeoutError')) ||
            (err instanceof Error &&
              (err.name === 'AbortError' || err.name === 'TimeoutError'));
          const next = dispatchFlow({
            type: 'timeout',
            requestId,
            message: ANALYZE_TIMEOUT_MESSAGE,
          });
          if (next.view.kind === 'waiting') continue;
          if (!aborted) {
            console.error('Error fetching data:', err);
          }
          return;
        } finally {
          if (analyzeAbortRef.current === controller) {
            analyzeAbortRef.current = null;
          }
        }
      }
    },
    [dispatchFlow],
  );

  useEffect(() => {
    mountedRef.current = true;
    if (seeded && !autoRanRef.current) {
      autoRanRef.current = true;
      void runAnalyze(seeded);
    }
    return () => {
      mountedRef.current = false;
      analyzeAbortRef.current?.abort();
    };
  }, [seeded, runAnalyze]);

  const handleSearch = () => {
    void runAnalyze(ticker);
  };

  const handleKeyDown = (e: KeyboardEvent) => {
    if (e.key === 'Enter') {
      handleSearch();
    }
  };

  const waiting = view.kind === 'waiting';
  const ready = view.kind === 'ready' ? view.data : null;
  const errorMessage = view.kind === 'error' ? view.message : null;

  const displayGroups = ready?.groups?.length ? ready.groups : LOCKED_GROUPS;
  const displayYears =
    view.kind === 'waiting'
      ? view.skeleton.years
      : ready
        ? ready.years
        : [];

  const dgs30Line =
    ready &&
    ready.treasury_dgs30_pct != null &&
    ready.treasury_dgs30_as_of
      ? `30Y Treasury (DGS30): ${Number(ready.treasury_dgs30_pct).toFixed(2)}% as of ${ready.treasury_dgs30_as_of}`
      : null;

  const headers =
    view.kind === 'waiting' || view.kind === 'ready'
      ? ['Metric', ...displayYears]
      : [];

  const rows =
    view.kind === 'waiting' || view.kind === 'ready'
      ? buildTableRows({
          groups: displayGroups,
          years: displayYears,
          rows: ready?.rows ?? null,
          treasuryLabel: ready?.treasury_label,
          dgs30Line,
          openGroups: openSections,
        })
      : [];

  const sourceLabel = (ready?.source || 'api').toUpperCase();
  const paybackLine = ready ? paybackSentence(ready.ticker, ready.payback) : null;
  const tickerSummary = ready
    ? buildTickerSummary({
        ticker: ready.ticker,
        years: ready.years,
        rows: ready.rows,
        message: ready.message,
        previous_close: ready.previous_close,
        payback: ready.payback,
        peers: ready.peers,
        paybackLine,
      })
    : null;
  const classLabel = ready ? classificationLabel(ready.classification) : null;
  const classScheme = ready ? classificationSchemeLabel(ready.classification) : null;
  const peersBlock = ready?.peers ?? null;
  const peersTitle = peersHeading(peersBlock);
  const peersSub = peersNote(peersBlock);
  const peersExtra = peersMore(peersBlock);
  const peersBlank = peersReason(peersBlock);
  const peersWidenLink = peersWiden(peersBlock);
  const cardTicker =
    view.kind === 'waiting' ? view.ticker : ready ? ready.ticker : null;

  return (
    <PageShell maxWidth="wide" centerViewport textAlign="center">
      <Link
        href="/"
        className="mx-auto mb-8 sm:mb-16 block w-full max-w-xs sm:max-w-sm md:max-w-md"
      >
        <Image
          src="/logo.svg"
          alt="LongMuch"
          width={500}
          height={500}
          unoptimized
          className="h-auto w-full"
        />
      </Link>
      <h1 className="sr-only">LongMuch</h1>

      <div className="flex flex-col sm:flex-row gap-3 sm:gap-4 w-full max-w-4xl mx-auto mb-8 sm:mb-16">
        <Input
          type="text"
          value={ticker}
          onChange={(e) => setTicker(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="enter stock ticker e.g. AAPL"
          autoCapitalize="characters"
          autoCorrect="off"
          spellCheck={false}
        />
        <Button
          onClick={handleSearch}
          disabled={waiting || !ticker.trim()}
        >
          Analyze
        </Button>
      </div>

      {seoSummary}

      {errorMessage && (
        <p className="text-danger mb-8" role="alert">
          {errorMessage}
        </p>
      )}

      {(view.kind === 'waiting' || view.kind === 'ready') && cardTicker && (
        <Card variant="raised" className="overflow-hidden text-left">
          {ready?.previous_close != null ? (
            <p
              className="text-lg sm:text-xl text-zinc-300 mb-1"
              data-testid="previous-close"
            >
              Previous close{' '}
              <span className="font-semibold">
                ${Number(ready.previous_close).toFixed(2)}
              </span>
              {ready.previous_close_as_of
                ? ` as of ${ready.previous_close_as_of}`
                : ''}
            </p>
          ) : null}
          <h2
            className="text-lg sm:text-xl text-zinc-300 mb-4 break-words"
            data-testid="company-heading"
          >
            {view.kind === 'waiting'
              ? `${cardTicker} Financial Metrics`
              : `${headingWithCompany(cardTicker, ready?.company_name)} Financial Metrics | source : ${sourceLabel}`}
          </h2>
          {classLabel ? (
            <p className="mb-2 text-sm sm:text-base" data-testid="classification">
              <span>{classLabel}</span>
              {classScheme ? (
                <span className="ml-2 text-xs text-zinc-500">{classScheme}</span>
              ) : null}
            </p>
          ) : null}
          {view.kind === 'ready' && ready ? (
            <p className="mb-4">
              <TextLink
                href={`https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${encodeURIComponent((ready.cik && ready.cik.trim()) || ready.ticker)}&type=10-K&dateb=&owner=include&count=40`}
                target="_blank"
                rel="noopener noreferrer"
                data-testid="sec-source-link"
              >
                Source: SEC filings
              </TextLink>
            </p>
          ) : null}
          {view.kind === 'ready' && tickerSummary ? (
            <section
              className="text-sm sm:text-base text-zinc-300 mb-4"
              data-testid="ticker-summary"
            >
              {tickerSummary}
              {ready?.oe_basis_note ? (
                <span className="ml-1 text-xs text-zinc-500" data-testid="oe-basis-note">
                  {ready.oe_basis_note}
                </span>
              ) : null}
            </section>
          ) : null}
          {view.kind === 'waiting' && (
            <p
              className="text-sm sm:text-base text-zinc-400 mb-4 inline-flex items-center gap-2"
              data-testid="analyze-wait-status"
              aria-live="polite"
            >
              <progress aria-label="Loading" className="lm-spinner shrink-0" />
              {WAIT_STATUS}
            </p>
          )}
          <div className="mb-2 flex justify-end gap-4 text-sm">
            <button
              type="button"
              data-testid="sections-expand-all"
              onClick={() => applyOpenSections(new Set(SECTION_IDS))}
              className="text-zinc-400 hover:text-zinc-100"
            >
              Expand all
            </button>
            <button
              type="button"
              data-testid="sections-collapse-all"
              onClick={() => applyOpenSections(new Set())}
              className="text-zinc-400 hover:text-zinc-100"
            >
              Collapse all
            </button>
          </div>
          <DataTable
            headers={headers}
            rows={rows}
            loading={view.kind === 'waiting'}
            onToggleGroup={toggleSection}
          />
          {peersTitle && peersBlock ? (
            <section className="mt-6" data-testid="peers-section">
              <h3 className="text-base sm:text-lg text-zinc-300 mb-1">
                <DisclosureButton
                  sectionId={PEERS_SECTION}
                  open={openSections.has(PEERS_SECTION)}
                  onToggle={toggleSection}
                >
                  {peersTitle}
                </DisclosureButton>
              </h3>
              {openSections.has(PEERS_SECTION) ? (
                <>
                  {peersSub || peersWidenLink ? (
                    <p className="text-sm text-zinc-500 mb-2" data-testid="peers-note">
                      {peersSub}
                      {peersSub && peersWidenLink ? ' · ' : null}
                      {peersWidenLink ? (
                        <Link
                          href={peersWidenLink.href}
                          data-testid="peers-widen-link"
                          className="underline underline-offset-4 text-zinc-300 hover:text-white"
                        >
                          {peersWidenLink.label}
                        </Link>
                      ) : null}
                    </p>
                  ) : null}
                  {peersBlock.rows && peersBlock.rows.length > 0 ? (
                    <div className="max-h-[70vh] overflow-auto">
                      <table className="w-full min-w-[36rem] text-sm sm:text-base border-separate border-spacing-0">
                        <thead>
                          <tr className="border-b border-edge">
                            {SECTOR_TABLE_HEADERS.map((header, index) => {
                              const key =
                                header === 'OE yield' ? 'oe_yield' : header === 'NI margin' ? 'ni_margin' : null;
                              const active = key != null && peerSort === key;
                              return (
                              <th
                                key={header}
                                aria-sort={key ? (active ? 'descending' : 'none') : undefined}
                                className={`text-left py-2 sm:py-3 px-2 font-semibold text-zinc-400 whitespace-nowrap sticky top-0 border-b border-edge bg-canvas z-20${
                                  index === 0 ? ' left-0 z-30' : ' border-l border-edge/40'
                                }`}
                              >
                                {key ? (
                                  <button
                                    type="button"
                                    onClick={() => setPeerSort(key)}
                                    className={active ? 'text-white' : 'hover:text-white'}
                                  >
                                    {header}
                                  </button>
                                ) : (
                                  header
                                )}
                              </th>
                              );
                            })}
                          </tr>
                        </thead>
                        <tbody>
                          {sortPeerRows(peersBlock.rows, peerSort).map((row) => {
                            const isCurrent = row.current === true;
                            const isDash = Boolean(row.missing);
                            const cells = sectorCells(row);
                            return (
                              <tr
                                key={`${row.ticker}-${isCurrent ? 'current' : 'peer'}`}
                                data-testid="peer-row"
                                data-current={isCurrent ? 'true' : 'false'}
                                data-dash={isDash ? 'true' : 'false'}
                                aria-current={isCurrent ? 'true' : undefined}
                                className={
                                  isCurrent
                                    ? 'bg-zinc-800 font-semibold'
                                    : 'bg-canvas'
                                }
                              >
                                <td
                                  className={`py-2 sm:py-3 px-2 whitespace-normal max-w-[16rem] sm:max-w-xs sticky left-0 z-10 ${
                                    isCurrent ? 'bg-zinc-800' : 'bg-canvas'
                                  }`}
                                >
                                  <Link
                                    href={`/${row.ticker}`}
                                    data-testid="peer-link"
                                    title={row.name ?? undefined}
                                    className={`underline underline-offset-4 hover:text-white ${
                                      isCurrent ? 'text-white' : 'text-zinc-200'
                                    }`}
                                  >
                                    {row.ticker}
                                  </Link>
                                </td>
                                {cells.map((text, i) => {
                                  if (i === OE_YIELD_CELL_INDEX) {
                                    return (
                                      <td
                                        key="OE yield"
                                        className="py-2 sm:py-3 px-2 text-zinc-300 whitespace-nowrap border-l border-edge/40"
                                      >
                                        <span data-testid="peer-oe-yield">
                                          {text}
                                          {row.oe_yield != null && row.oe_basis_note ? (
                                            <span className="ml-1 text-xs text-zinc-500">{row.oe_basis_note}</span>
                                          ) : null}
                                        </span>
                                      </td>
                                    );
                                  }
                                  if (i === PRICE_CELL_INDEX) {
                                    const cell = priceCell(row);
                                    return (
                                      <td
                                        key="Price"
                                        className="py-2 sm:py-3 px-2 text-zinc-300 whitespace-nowrap border-l border-edge/40"
                                      >
                                        <span data-testid="peer-price" title={cell.title ?? undefined}>
                                          {cell.amount}
                                          {cell.asOf ? (
                                            <span className="ml-1 text-xs text-zinc-500">{cell.asOf}</span>
                                          ) : null}
                                        </span>
                                      </td>
                                    );
                                  }
                                  if (i !== DEBT_CELL_INDEX) {
                                    return (
                                      <td
                                        key={SECTOR_TABLE_HEADERS[i + 1]}
                                        className="py-2 sm:py-3 px-2 text-zinc-300 whitespace-nowrap border-l border-edge/40"
                                      >
                                        {text}
                                      </td>
                                    );
                                  }
                                  const { title } = debtCell(row);
                                  return (
                                    <td
                                      key="de"
                                      className="py-2 sm:py-3 px-2 text-zinc-300 whitespace-nowrap border-l border-edge/40"
                                    >
                                      <span
                                        data-testid="peer-de"
                                        title={title ?? undefined}
                                        className={
                                          title
                                            ? 'cursor-help underline decoration-dotted underline-offset-4'
                                            : undefined
                                        }
                                      >
                                        {text}
                                      </span>
                                    </td>
                                  );
                                })}
                              </tr>
                            );
                          })}
                        </tbody>
                      </table>
                    </div>
                  ) : (
                    <ul className="flex flex-wrap gap-x-4 gap-y-2 text-sm sm:text-base">
                      {peersBlock.peers.map((peer) => (
                        <li key={peer.ticker}>
                          <Link
                            href={`/${peer.ticker}`}
                            data-testid="peer-link"
                            title={peer.name ?? undefined}
                            className="underline underline-offset-4 text-zinc-200 hover:text-white"
                          >
                            {peer.ticker}
                          </Link>
                          {peerRevenue(peer) ? (
                            <span className="ml-1 text-zinc-500 text-xs sm:text-sm" data-testid="peer-revenue">
                              {peerRevenue(peer)}
                            </span>
                          ) : null}
                        </li>
                      ))}
                      {peersExtra ? <li className="text-zinc-500">{peersExtra}</li> : null}
                    </ul>
                  )}
                  {peersBlank ? (
                    <p className="text-sm text-zinc-500" data-testid="peers-reason">
                      {peersBlank}
                    </p>
                  ) : null}
                </>
              ) : null}
            </section>
          ) : null}
          {ready && ready.classification?.scheme === 'gics' && sectorSnap ? (
            <SectorTable
              key={ready.ticker}
              data={sectorTableData(sectorSnap, {
                kind: 'ticker',
                ticker: ready.ticker,
                subIndustry: ready.classification.industry ?? null,
                sector: ready.classification.sector ?? null,
              })}
              open={openSections.has(SECTOR_SECTION)}
              onToggle={toggleSection}
            />
          ) : null}
        </Card>
      )}

      <p className="mt-8 sm:mt-12 text-muted-2 text-sm sm:text-lg px-1">
        All available annual 10-K years. No login. No ads. No bloat.
      </p>
    </PageShell>
  );
}
