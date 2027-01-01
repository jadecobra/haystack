'use client';

import Image from 'next/image';
import { useRouter } from 'next/navigation';
import { Button, Card, DataTable, DisclosureButton, Input, PageShell, TextLink } from './components';
import { TickerReport } from './components/ticker-report';
import { buildTickerReport } from '../lib/tickerReport';
import { debtCaveat, debtFilterSummary, isFinancialsSector } from '../lib/debtFilter';
import {
  classificationLabel,
  classificationSchemeLabel,
} from '../lib/classificationLabel';
import {
  peerRevenue,
  peersHeading,
  peersNote,
  peersMore,
  peersReason,
  peersWiden,
} from '../lib/peersCopy';
import {
  DEBT_CELL_INDEX,
  OE_YIELD_CELL_INDEX,
  PRICE_CELL_INDEX,
  SECTOR_TABLE_HEADERS,
  debtCell,
  debtCellClassName,
  priceCell,
  sectorCells,
  sectorTableData,
  sortPeerRows,
  type PeerSortKey,
  type SectorSnapshot,
} from '../lib/sectorTable';
import { SectorTable } from './sector-table';
import { normalizeTickerSegment } from './utils/ticker';
import type { Analysis, MetricRow } from '../lib/analysis';
import type { AnalyzeView } from '../lib/analyzeFlow';
import Link from 'next/link';
import { LOCKED_GROUPS, type LockedGroup as MetricGroup } from '../lib/locked-groups';
import { OPEN_SECTIONS_PARAM, openSectionsQuery, parseOpenSections } from '../lib/openSections';

import {
  useState,
  useTransition,
  type KeyboardEvent,
  type ReactNode,
} from 'react';

const WAIT_STATUS = 'Working…';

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
              className="text-role-caption text-subtle font-normal mt-1 whitespace-normal"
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

function syncOpenSectionsQuery(value: string | null) {
  const url = new URL(window.location.href);
  if (value === null) url.searchParams.delete(OPEN_SECTIONS_PARAM);
  else url.searchParams.set(OPEN_SECTIONS_PARAM, value);
  window.history.replaceState(window.history.state, '', url);
}

const PEERS_SECTION = 'peers';
const SECTOR_SECTION = 'sector';
const SECTION_IDS = [...LOCKED_GROUPS.map((group) => group.id), PEERS_SECTION, SECTOR_SECTION];

type AnalyzePageProps = {
  initialTicker?: string;
  initialOpenSections?: string | null;
  /** Server-rendered screen summary; lands in the first HTML response. */
  seoSummary?: ReactNode;
  afterResults?: ReactNode;
  initialView?: AnalyzeView<Analysis>;
  initialSectorSnap?: SectorSnapshot | null;
};

export function AnalyzePage({
  initialTicker,
  initialOpenSections,
  seoSummary,
  afterResults,
  initialView,
  initialSectorSnap,
}: AnalyzePageProps) {
  const router = useRouter();
  const [isPending, startTransition] = useTransition();
  const seeded = initialTicker
    ? normalizeTickerSegment(initialTicker) ?? ''
    : '';
  const [ticker, setTicker] = useState(seeded);
  const view: AnalyzeView<Analysis> = initialView ?? { kind: 'idle' };

  const [peerSort, setPeerSort] = useState<PeerSortKey>('oe_yield');
  const [peersDebtNone, setPeersDebtNone] = useState(false);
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
  const sectorSnap = initialSectorSnap ?? null;

  const handleSearch = () => {
    const symbol = normalizeTickerSegment(ticker);
    if (!symbol) return;
    startTransition(() => {
      router.push(`/${symbol}`);
    });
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
  const classLabel = ready ? classificationLabel(ready.classification) : null;
  const classScheme = ready ? classificationSchemeLabel(ready.classification) : null;
  const peersBlock = ready?.peers ?? null;
  const peersTitle = peersHeading(peersBlock);
  const peersSub = peersNote(peersBlock);
  const peersExtra = peersMore(peersBlock);
  const peersBlank = peersReason(peersBlock);
  const peersWidenLink = peersWiden(peersBlock);
  const peerRows = peersBlock?.rows ?? [];
  const isFinancialsTicker =
    isFinancialsSector(ready?.classification?.sector) ||
    peerRows.some((row) => row.current && isFinancialsSector(row.sector));
  const showPeersDebtToggle = !isFinancialsTicker && peerRows.length > 0;
  const effectivePeersDebtNone = peersDebtNone && showPeersDebtToggle;
  const peerDebtSummary = debtFilterSummary(peerRows, effectivePeersDebtNone);
  const cardTicker =
    view.kind === 'waiting' ? view.ticker : ready ? ready.ticker : null;

  return (
    <PageShell maxWidth="wide" centerViewport textAlign="center">
      <Link
        href="/"
        className="mx-auto mb-8 sm:mb-16 block w-full max-w-xs sm:max-w-sm md:max-w-md rounded-control-md lm-focus-ring"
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
          disabled={waiting || isPending || !ticker.trim()}
        >
          Analyze
        </Button>
      </div>

      {seoSummary}

      {errorMessage && (
        <p className="text-role-body text-danger mb-8" role="alert">
          {errorMessage}
        </p>
      )}

      {(view.kind === 'waiting' || view.kind === 'ready') && cardTicker && (
        <Card variant="raised" className="overflow-hidden text-left">
          <h2
            className="text-role-section text-strong mb-1 break-words"
            data-testid="company-heading"
          >
            {view.kind === 'waiting'
              ? `${cardTicker} Financial Metrics`
              : ready?.company_name?.trim()
                ? `${ready.company_name.trim()} (${cardTicker})`
                : cardTicker}
          </h2>
          {classLabel ? (
            <p
              className="mb-4 text-role-caption text-muted"
              data-testid="classification"
            >
              <span>{classLabel}</span>
              {classScheme ? (
                <span className="text-subtle"> · {classScheme}</span>
              ) : null}
            </p>
          ) : null}
          {view.kind === 'waiting' && (
            <p
              className="text-role-caption text-muted mb-4 inline-flex items-center gap-2"
              data-testid="analyze-wait-status"
              aria-live="polite"
            >
              <progress aria-label="Loading" className="lm-spinner shrink-0" />
              {WAIT_STATUS}
            </p>
          )}
          {view.kind === 'ready' && ready ? (
            <TickerReport
              report={buildTickerReport(ready, {
                fiscalYearEndPrices: ready.fiscal_year_end_prices ?? undefined,
              })}
            />
          ) : null}
          <div className="mb-2 flex flex-wrap items-center justify-between gap-4 text-role-caption">
            {view.kind === 'ready' && ready ? (
              <TextLink
                href={`https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK=${encodeURIComponent((ready.cik && ready.cik.trim()) || ready.ticker)}&type=10-K&dateb=&owner=include&count=40`}
                target="_blank"
                rel="noopener noreferrer"
                data-testid="sec-source-link"
              >
                Source: SEC filings ({sourceLabel})
              </TextLink>
            ) : (
              <span />
            )}
            <div className="flex items-center gap-4">
              <Button
                variant="ghost"
                size="sm"
                data-testid="sections-expand-all"
                onClick={() => applyOpenSections(new Set(SECTION_IDS))}
                className="text-muted hover:text-strong"
              >
                Expand all
              </Button>
              <Button
                variant="ghost"
                size="sm"
                data-testid="sections-collapse-all"
                onClick={() => applyOpenSections(new Set())}
                className="text-muted hover:text-strong"
              >
                Collapse all
              </Button>
            </div>
          </div>
          <DataTable
            headers={headers}
            rows={rows}
            loading={view.kind === 'waiting'}
            onToggleGroup={toggleSection}
          />
          {peersTitle && peersBlock ? (
            <section className="mt-6" data-testid="peers-section">
              <div className="flex flex-wrap items-center justify-between gap-2 mb-1">
                <h3 className="text-role-card text-strong">
                  <DisclosureButton
                    sectionId={PEERS_SECTION}
                    open={openSections.has(PEERS_SECTION)}
                    onToggle={toggleSection}
                  >
                    {peersTitle}
                  </DisclosureButton>
                </h3>
                {openSections.has(PEERS_SECTION) && showPeersDebtToggle ? (
                  <Button
                    variant="secondary"
                    size="sm"
                    aria-pressed={effectivePeersDebtNone}
                    data-testid="peers-debt-toggle"
                    onClick={() => setPeersDebtNone((prev) => !prev)}
                    className={
                      effectivePeersDebtNone
                        ? 'border-edge-focus bg-surface-active text-strong'
                        : 'border-edge-control bg-transparent text-body hover:bg-surface-hover hover:text-strong'
                    }
                  >
                    No debt
                  </Button>
                ) : null}
              </div>
              {openSections.has(PEERS_SECTION) ? (
                <>
                  {effectivePeersDebtNone ? (
                    <>
                      <p className="text-role-caption text-subtle mb-1" data-testid="peers-debt-count">
                        {peerDebtSummary.shown.length} of {peerDebtSummary.total} names
                      </p>
                      <p className="text-role-caption text-subtle mb-2" data-testid="peers-debt-caveat">
                        {debtCaveat(peerDebtSummary.unknownExcluded)}
                      </p>
                    </>
                  ) : null}
                  {peersSub || peersWidenLink ? (
                    <p className="text-role-caption text-subtle mb-2" data-testid="peers-note">
                      {peersSub}
                      {peersSub && peersWidenLink ? ' · ' : null}
                      {peersWidenLink ? (
                        <TextLink
                          href={peersWidenLink.href}
                          data-testid="peers-widen-link"
                          className="text-body"
                        >
                          {peersWidenLink.label}
                        </TextLink>
                      ) : null}
                    </p>
                  ) : null}
                  {peersBlock.rows && peersBlock.rows.length > 0 ? (
                    effectivePeersDebtNone && peerDebtSummary.shown.length === 0 ? (
                      <p className="text-role-caption text-muted" data-testid="peers-debt-empty">
                        No debt-free peers in this table.
                      </p>
                    ) : (
                    <div className="max-h-[70vh] overflow-auto">
                      <table className="w-full min-w-[36rem] text-role-caption sm:text-role-body border-separate border-spacing-0">
                        <thead>
                          <tr className="border-b border-table-border">
                            {SECTOR_TABLE_HEADERS.map((header, index) => {
                              const key =
                                header === 'OE yield' ? 'oe_yield' : header === 'NI margin' ? 'ni_margin' : null;
                              const active = key != null && peerSort === key;
                              return (
                              <th
                                key={header}
                                scope="col"
                                aria-sort={key ? (active ? 'descending' : 'none') : undefined}
                                className={`text-left py-2 sm:py-3 px-2 font-semibold text-muted whitespace-nowrap sticky top-0 border-b border-table-border bg-canvas z-20${
                                  index === 0 ? ' left-0 z-30' : ' border-l border-table-border-subtle'
                                }`}
                              >
                                {key ? (
                                  <Button
                                    variant="ghost"
                                    size="sm"
                                    onClick={() => setPeerSort(key)}
                                    className={active ? 'px-2 text-strong' : 'px-2 text-muted hover:text-strong'}
                                  >
                                    {header}
                                  </Button>
                                ) : (
                                  header
                                )}
                              </th>
                              );
                            })}
                          </tr>
                        </thead>
                        <tbody>
                          {sortPeerRows(peerDebtSummary.shown, peerSort).map((row) => {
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
                                    ? 'bg-surface-hover font-semibold'
                                    : 'bg-canvas'
                                }
                              >
                                <td
                                  className={`py-2 sm:py-3 px-2 whitespace-normal max-w-[16rem] sm:max-w-xs sticky left-0 z-10 ${
                                    isCurrent ? 'bg-surface-hover' : 'bg-canvas'
                                  }`}
                                >
                                  <TextLink
                                    href={`/${row.ticker}`}
                                    data-testid="peer-link"
                                    title={row.name ?? undefined}
                                    className={isCurrent ? 'text-strong' : 'text-body'}
                                  >
                                    {row.ticker}
                                  </TextLink>
                                </td>
                                {cells.map((text, i) => {
                                  if (i === OE_YIELD_CELL_INDEX) {
                                    return (
                                      <td
                                        key="OE yield"
                                        className="py-2 sm:py-3 px-2 text-body tabular-nums whitespace-nowrap border-l border-table-border-subtle"
                                      >
                                        <span data-testid="peer-oe-yield">
                                          {text}
                                          {row.oe_yield != null && row.oe_basis_note ? (
                                            <span className="ml-1 text-role-caption text-subtle">{row.oe_basis_note}</span>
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
                                        className="py-2 sm:py-3 px-2 text-body tabular-nums whitespace-nowrap border-l border-table-border-subtle"
                                      >
                                        <span data-testid="peer-price" title={cell.title ?? undefined}>
                                          {cell.amount}
                                          {cell.asOf ? (
                                            <span className="ml-1 text-role-caption text-subtle">{cell.asOf}</span>
                                          ) : null}
                                        </span>
                                      </td>
                                    );
                                  }
                                  if (i !== DEBT_CELL_INDEX) {
                                    return (
                                      <td
                                        key={SECTOR_TABLE_HEADERS[i + 1]}
                                        className="py-2 sm:py-3 px-2 text-body tabular-nums whitespace-nowrap border-l border-table-border-subtle"
                                      >
                                        {text}
                                      </td>
                                    );
                                  }
                                  const { title } = debtCell(row);
                                  return (
                                    <td
                                      key="de"
                                      className="py-2 sm:py-3 px-2 text-body tabular-nums whitespace-nowrap border-l border-table-border-subtle"
                                    >
                                      <span
                                        data-testid="peer-de"
                                        title={title ?? undefined}
                                        className={debtCellClassName(title, text)}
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
                    )
                  ) : (
                    <ul className="flex flex-wrap gap-x-4 gap-y-2 text-role-caption sm:text-role-body">
                      {peersBlock.peers.map((peer) => (
                        <li key={peer.ticker}>
                          <TextLink
                            href={`/${peer.ticker}`}
                            data-testid="peer-link"
                            title={peer.name ?? undefined}
                            className="text-body"
                          >
                            {peer.ticker}
                          </TextLink>
                          {peerRevenue(peer) ? (
                            <span className="ml-1 text-subtle text-role-caption" data-testid="peer-revenue">
                              {peerRevenue(peer)}
                            </span>
                          ) : null}
                        </li>
                      ))}
                      {peersExtra ? <li className="text-subtle">{peersExtra}</li> : null}
                    </ul>
                  )}
                  {peersBlank ? (
                    <p className="text-role-caption text-subtle" data-testid="peers-reason">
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

      {afterResults}

      <p className="mt-8 sm:mt-12 text-subtle text-role-body px-1">
        All available annual 10-K years. No login. No ads. No bloat.
      </p>
    </PageShell>
  );
}
