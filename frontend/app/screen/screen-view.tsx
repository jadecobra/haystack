"use client";

import { Button, Card, DataTable, PageShell, TextLink } from "../components";
import { usePathname, useSearchParams } from "next/navigation";
import type { ReactNode } from "react";
import { debtCaveat, debtFilterSummary, isFinancialsSector, parseDebtNone } from "@/lib/debtFilter";
import { formatBuiltLabel } from "@/lib/formatBuilt";
import { parseSicQuery } from "@/lib/screenSic";
import { indexLabel, parseScreenIndex, type ScreenIndex } from "@/lib/sectorTable";
import { buildScreenSummary } from "@/lib/screenSummary";
import { SCREEN_INDEXES, tierRows, type ScreenModel } from "./screen-model";

const WAIT_STATUS = "Working…";
const SKELETON_ROW_COUNT = 12;
const BASE_HEADERS = ["Rank", "Ticker", "Name", "OE yield", "OE / share", "Prior close", "FY"];

function fmtPct(value: number | null): string {
  if (value === null) return "—";
  return `${(value * 100).toFixed(2)}%`;
}

function fmtMoney(value: number | null): string {
  if (value === null) return "—";
  return `$${value.toFixed(2)}`;
}

const DEFAULT_CAVEAT =
  "Trailing annual owner earnings per share divided by prior close — not live, not a growth screen.";

function skeletonRows(columnCount: number): Array<{ kind: "data"; cells: ReactNode[] }> {
  const dash = Array.from({ length: columnCount }, () => "—");
  return Array.from({ length: SKELETON_ROW_COUNT }, () => ({
    kind: "data" as const,
    cells: dash,
  }));
}

function filterChipClass(active: boolean): string {
  return active
    ? "border-edge-focus bg-surface-active text-strong"
    : "border-edge-control bg-transparent text-body hover:bg-surface-hover hover:text-strong";
}

export type ScreenViewProps =
  | { status: "waiting" }
  | { status: "loaded"; model: ScreenModel | null };

export function ScreenView(props: ScreenViewProps) {
  const searchParams = useSearchParams();
  const pathname = usePathname();
  const debtNone = parseDebtNone(searchParams.get("debt"));
  const sectorFilter = searchParams.get("sector");
  const sicFilter = parseSicQuery(searchParams.get("sic"));
  const rawIndex = searchParams.get("index");
  const activeIndex: ScreenIndex =
    rawIndex !== null
      ? parseScreenIndex(rawIndex)
      : sicFilter != null
        ? "sp1500"
        : "sp500";

  const waiting = props.status === "waiting";
  const model = props.status === "loaded" ? props.model : null;
  const tier = model?.tiers[activeIndex] ?? null;
  const data = tier ? model : null;
  const loadError =
    waiting || data
      ? null
      : model
        ? `Could not load the ${indexLabel(activeIndex)} screen.`
        : "Screen snapshot is empty.";

  const sicName = sicFilter == null ? null : (data?.sicNames[String(sicFilter)] ?? null);
  const pricedRows = data ? tierRows(data, activeIndex) : [];
  const debtSummary = debtFilterSummary(pricedRows, debtNone);
  const shownRows = debtSummary.shown
    .filter((row) => !sectorFilter || row.sector === sectorFilter)
    .filter((row) => sicFilter == null || row.sic === sicFilter);
  const filtered = debtNone || Boolean(sectorFilter) || sicFilter != null;
  const unknownExcluded = debtSummary.unknownExcluded;
  const unranked = tier?.unranked ?? [];

  const replaceQuery = (params: URLSearchParams) => {
    const query = params.toString();
    window.history.replaceState(null, "", query ? `${pathname}?${query}` : pathname);
  };

  const selectIndex = (next: ScreenIndex) => {
    const params = new URLSearchParams(searchParams.toString());
    if (next === "sp500" && sicFilter == null) {
      params.delete("index");
    } else {
      params.set("index", next);
    }
    replaceQuery(params);
  };

  const toggleDebt = () => {
    const params = new URLSearchParams(searchParams.toString());
    if (debtNone) params.delete("debt");
    else params.set("debt", "none");
    replaceQuery(params);
  };

  const showIndexCol = activeIndex === "sp1500";
  const headers = showIndexCol ? [...BASE_HEADERS, "Index"] : BASE_HEADERS;

  const rows = shownRows.map((row, index) => {
    const cells: ReactNode[] = [
      String(index + 1),
      <TextLink
        key={row.ticker}
        href={`/${row.ticker}`}
        className="text-strong"
      >
        {row.ticker}
      </TextLink>,
      row.name ?? "—",
      <span key="oe-yield" data-testid="screen-oe-yield">
        {fmtPct(row.oe_yield)}
        {row.oe_yield != null && row.oe_basis_note ? (
          <span className="ml-1 text-role-caption text-subtle">{row.oe_basis_note}</span>
        ) : null}
      </span>,
      fmtMoney(row.oe_per_share),
      fmtMoney(row.price),
      String(row.fy ?? "—"),
    ];
    if (showIndexCol) {
      cells.push(row.index ? indexLabel(row.index) : "—");
    }
    return { kind: "data" as const, cells };
  });

  const showTable = waiting || data !== null;
  const heading =
    activeIndex === "sp500"
      ? "S&P 500 owner-earnings yield"
      : `${indexLabel(activeIndex)} owner-earnings yield`;
  const screenSummary = data
    ? buildScreenSummary({
        indexLabel: indexLabel(activeIndex),
        priceAsOf: data.priceAsOf,
        rows: shownRows,
        excludedCount: tier?.excludedCount ?? 0,
      })
    : null;
  const skipped = tier?.skipped ?? 0;

  return (
    <PageShell maxWidth="wide" textAlign="start">
      <p className="mb-6 text-role-caption text-subtle">
        <TextLink href="/">Back to LongMuch</TextLink>
        {" · "}
        <TextLink href={activeIndex === "sp1500" ? "/sectors?index=sp1500" : "/sectors"}>
          Top by sector
        </TextLink>
      </p>
      <h1 className="text-role-display text-strong mb-4">{heading}</h1>
      <div
        className="flex flex-wrap items-center gap-2 mb-4"
        role="group"
        aria-label="Index universe"
        data-testid="screen-index-toggle"
      >
        {SCREEN_INDEXES.map((idx) => (
          <Button
            key={idx}
            type="button"
            size="sm"
            variant="secondary"
            aria-pressed={activeIndex === idx}
            data-testid={`screen-index-${idx}`}
            onClick={() => selectIndex(idx)}
            className={filterChipClass(activeIndex === idx)}
          >
            {indexLabel(idx)}
          </Button>
        ))}
      </div>
      {data ? (
        <p
          className="text-xl sm:text-3xl text-body mb-3"
          data-testid="screen-as-of"
        >
          Prices as of {data.priceAsOf ?? "—"}
          <span className="block text-role-body sm:text-xl text-muted mt-1">
            {formatBuiltLabel(data.builtAt)}
          </span>
        </p>
      ) : waiting ? (
        <p
          className="text-role-caption sm:text-role-body text-muted mb-3 inline-flex items-center gap-2"
          data-testid="screen-wait-status"
          aria-live="polite"
        >
          <progress aria-label="Loading" className="lm-spinner shrink-0" />
          {WAIT_STATUS}
        </p>
      ) : null}
      <p className="text-muted mb-6 text-role-caption sm:text-role-body">
        {data?.caveat ?? DEFAULT_CAVEAT}
      </p>
      {!waiting && (data?.stale || data?.error || loadError) && (
        <p className="text-danger mb-6" role="alert">
          {loadError ||
            (data?.stale
              ? `Stale snapshot. ${data.error ?? ""}`.trim()
              : data?.error)}
        </p>
      )}
      {showTable && (
        <Card variant="raised" className="overflow-hidden text-left">
          {data ? (
            <div className="mb-3">
              <div className="flex flex-wrap items-center gap-3">
                <p className="text-role-caption text-muted">
                  {filtered
                    ? `${shownRows.length} of ${pricedRows.length} names`
                    : `${pricedRows.length} names`}
                  {` · ${indexLabel(activeIndex)} constituents (list may lag index changes)`}
                  {skipped > 0 ? ` · ${skipped} skipped` : ""}
                </p>
                <Button
                  type="button"
                  size="sm"
                  variant="secondary"
                  aria-pressed={debtNone}
                  data-testid="screen-debt-toggle"
                  onClick={toggleDebt}
                  className={filterChipClass(debtNone)}
                >
                  No debt
                </Button>
              </div>
              {debtNone ? (
                <p
                  className="text-role-caption text-subtle mt-2"
                  data-testid="screen-debt-caveat"
                >
                  {debtCaveat(unknownExcluded)}
                </p>
              ) : null}
            </div>
          ) : null}
          {sectorFilter ? (
            <p
              className="text-role-caption text-body mb-3"
              data-testid="screen-sector-filter"
            >
              Sector: {sectorFilter} · <TextLink href="/screen">clear</TextLink>
              {isFinancialsSector(sectorFilter)
                ? " · Owner earnings fit banks and insurers poorly; Financials are left out of the No debt view."
                : ""}
            </p>
          ) : null}
          {sicFilter != null ? (
            <p className="text-role-caption text-body mb-3" data-testid="screen-sic-filter">
              Industry: {sicName ?? `SIC ${sicFilter}`}
              {sicName ? ` (SIC ${sicFilter})` : ""} · <TextLink href="/screen">clear</TextLink>
            </p>
          ) : null}
          {screenSummary ? (
            <p className="text-role-caption sm:text-role-body text-body mb-3" data-testid="screen-summary">
              {screenSummary}
            </p>
          ) : null}
          <DataTable
            headers={headers}
            loading={waiting}
            rows={waiting ? skeletonRows(headers.length) : rows}
          />
        </Card>
      )}
      {data && unranked.length > 0 ? (
        <section className="mt-8 text-left" data-testid="screen-unranked">
          <h2 className="text-role-card text-strong mb-3">Not ranked ({unranked.length})</h2>
          <ul className="space-y-2 text-role-caption text-body">
            {unranked.map((item) => (
              <li key={item.ticker} data-testid="screen-unranked-row">
                <TextLink
                  href={`/${item.ticker}`}
                  className="text-strong"
                >
                  {item.ticker}
                </TextLink>
                {item.name ? <span className="text-muted"> {item.name}</span> : null}
                <span> — {item.reason}</span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </PageShell>
  );
}
