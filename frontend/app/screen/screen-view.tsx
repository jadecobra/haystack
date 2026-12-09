"use client";

import { Card, DataTable, PageShell, TextLink } from "../components";
import Link from "next/link";
import { usePathname, useSearchParams } from "next/navigation";
import type { ReactNode } from "react";
import { formatBuiltLabel } from "@/lib/formatBuilt";
import { parseSicQuery, sicForTicker, sicIndustryName } from "@/lib/screenSic";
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

export type ScreenViewProps =
  | { status: "waiting" }
  | { status: "loaded"; model: ScreenModel | null };

export function ScreenView(props: ScreenViewProps) {
  const searchParams = useSearchParams();
  const pathname = usePathname();
  const debtNone = searchParams.get("debt") === "none";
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

  const sicName =
    sicFilter == null
      ? null
      : (data?.sicNames[String(sicFilter)] ?? sicIndustryName(sicFilter));
  const pricedRows = data ? tierRows(data, activeIndex) : [];
  const shownRows = pricedRows
    .filter((row) => !debtNone || row.debt_state === "zero")
    .filter((row) => !sectorFilter || row.sector === sectorFilter)
    .filter((row) => sicFilter == null || (row.sic ?? sicForTicker(row.ticker)) === sicFilter);
  const filtered = debtNone || Boolean(sectorFilter) || sicFilter != null;
  const unknownExcluded = pricedRows.filter((row) => row.debt_state === "unknown").length;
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
      <Link
        key={row.ticker}
        href={`/${row.ticker}`}
        className="underline underline-offset-4 text-zinc-100 hover:text-white"
      >
        {row.ticker}
      </Link>,
      row.name ?? "—",
      <span key="oe-yield" data-testid="screen-oe-yield">
        {fmtPct(row.oe_yield)}
        {row.oe_yield != null && row.oe_basis_note ? (
          <span className="ml-1 text-xs text-zinc-500">{row.oe_basis_note}</span>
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
      <p className="mb-6 text-sm text-zinc-500">
        <TextLink href="/">Back to LongMuch</TextLink>
        {" · "}
        <TextLink href={activeIndex === "sp1500" ? "/sectors?index=sp1500" : "/sectors"}>
          Top by sector
        </TextLink>
      </p>
      <h1 className="text-3xl sm:text-5xl font-bold tracking-tighter mb-4">{heading}</h1>
      <div
        className="flex flex-wrap items-center gap-1.5 mb-4"
        role="group"
        aria-label="Index universe"
        data-testid="screen-index-toggle"
      >
        {SCREEN_INDEXES.map((idx) => (
          <button
            key={idx}
            type="button"
            aria-pressed={activeIndex === idx}
            data-testid={`screen-index-${idx}`}
            onClick={() => selectIndex(idx)}
            className={`text-sm rounded border px-2.5 py-1 ${
              activeIndex === idx
                ? "border-zinc-400 bg-zinc-800 text-zinc-100"
                : "border-zinc-600 text-zinc-300 hover:text-zinc-100"
            }`}
          >
            {indexLabel(idx)}
          </button>
        ))}
      </div>
      {data ? (
        <p
          className="text-xl sm:text-3xl text-zinc-200 mb-3"
          data-testid="screen-as-of"
        >
          Prices as of {data.priceAsOf ?? "—"}
          <span className="block text-base sm:text-xl text-zinc-400 mt-1">
            {formatBuiltLabel(data.builtAt)}
          </span>
        </p>
      ) : waiting ? (
        <p
          className="text-sm sm:text-base text-zinc-400 mb-3 inline-flex items-center gap-2"
          data-testid="screen-wait-status"
          aria-live="polite"
        >
          <progress aria-label="Loading" className="lm-spinner shrink-0" />
          {WAIT_STATUS}
        </p>
      ) : null}
      <p className="text-zinc-400 mb-6 text-sm sm:text-base">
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
                <p className="text-sm text-zinc-400">
                  {filtered
                    ? `${shownRows.length} of ${pricedRows.length} names`
                    : `${pricedRows.length} names`}
                  {` · ${indexLabel(activeIndex)} constituents (list may lag index changes)`}
                  {skipped > 0 ? ` · ${skipped} skipped` : ""}
                </p>
                <button
                  type="button"
                  aria-pressed={debtNone}
                  data-testid="screen-debt-toggle"
                  onClick={toggleDebt}
                  className={`text-sm rounded border px-2 py-1 ${
                    debtNone
                      ? "border-zinc-400 bg-zinc-800 text-zinc-100"
                      : "border-zinc-600 text-zinc-300 hover:text-zinc-100"
                  }`}
                >
                  No debt
                </button>
              </div>
              {debtNone ? (
                <p
                  className="text-sm text-zinc-500 mt-2"
                  data-testid="screen-debt-caveat"
                >
                  debt-free per reported XBRL; {unknownExcluded} unknown excluded; financials excluded
                </p>
              ) : null}
            </div>
          ) : null}
          {sectorFilter ? (
            <p
              className="text-sm text-zinc-300 mb-3"
              data-testid="screen-sector-filter"
            >
              Sector: {sectorFilter} · <TextLink href="/screen">clear</TextLink>
              {sectorFilter === "Financials"
                ? " · Owner earnings fit banks and insurers poorly; Financials are left out of the No debt view."
                : ""}
            </p>
          ) : null}
          {sicFilter != null ? (
            <p className="text-sm text-zinc-300 mb-3" data-testid="screen-sic-filter">
              Industry: {sicName ?? `SIC ${sicFilter}`}
              {sicName ? ` (SIC ${sicFilter})` : ""} · <TextLink href="/screen">clear</TextLink>
            </p>
          ) : null}
          {screenSummary ? (
            <p className="text-sm sm:text-base text-zinc-300 mb-3" data-testid="screen-summary">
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
          <h2 className="text-lg font-semibold mb-3">Not ranked ({unranked.length})</h2>
          <ul className="space-y-2 text-sm text-zinc-300">
            {unranked.map((item) => (
              <li key={item.ticker} data-testid="screen-unranked-row">
                <Link
                  href={`/${item.ticker}`}
                  className="underline underline-offset-4 text-zinc-100 hover:text-white"
                >
                  {item.ticker}
                </Link>
                {item.name ? <span className="text-zinc-400"> {item.name}</span> : null}
                <span> — {item.reason}</span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </PageShell>
  );
}
