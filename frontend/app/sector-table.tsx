"use client";

import { useState } from "react";
import { Button, DataTable, DisclosureButton, TextLink } from "./components";
import { cn } from "./utils/cn";
import { debtCaveat, debtFilterSummary, isFinancialsSector } from "@/lib/debtFilter";
import {
  DEBT_CELL_INDEX,
  OE_YIELD_CELL_INDEX,
  PRICE_CELL_INDEX,
  SECTOR_TABLE_HEADERS,
  debtCell,
  debtCellClassName,
  indexLabel,
  oeYieldCell,
  priceCell,
  sectorCells,
  sectorHref,
  sectorTableHeading,
  sectorTableNote,
  sortPeerRows,
  type PeerSortKey,
  type SectorRow,
  type SectorScope,
  type SectorTableData,
  type SectorTopData,
} from "@/lib/sectorTable";

function filterChipClass(active: boolean): string {
  return active
    ? "border-edge-focus bg-surface-active text-strong"
    : "border-edge-control bg-transparent text-body hover:bg-surface-hover hover:text-strong";
}

function renderScopeToggle(
  hasSp1500: boolean,
  effectiveScope: SectorScope,
  onSelect: (scope: SectorScope) => void,
) {
  if (!hasSp1500) return null;
  return (
    <div
      className="flex items-center gap-1"
      role="group"
      aria-label="Peer universe"
      data-testid="sector-scope-toggle"
    >
      {(["sp500", "sp1500"] as const).map((scope) => (
        <Button
          key={scope}
          type="button"
          size="sm"
          variant="secondary"
          aria-pressed={effectiveScope === scope}
          data-testid={`sector-scope-${scope}`}
          onClick={() => onSelect(scope)}
          className={filterChipClass(effectiveScope === scope)}
        >
          {indexLabel(scope)}
        </Button>
      ))}
    </div>
  );
}

function replaceDebtQuery(debtNone: boolean) {
  const url = new URL(window.location.href);
  if (debtNone) url.searchParams.set("debt", "none");
  else url.searchParams.delete("debt");
  window.history.replaceState(window.history.state, "", url);
}

function renderDebtToggle(debtNone: boolean, onToggle: () => void, testId: string) {
  return (
    <Button
      type="button"
      size="sm"
      variant="secondary"
      aria-pressed={debtNone}
      data-testid={testId}
      onClick={onToggle}
      className={filterChipClass(debtNone)}
    >
      No debt
    </Button>
  );
}

function renderOeYieldCell(row: SectorRow, text: string, testId: string) {
  return (
    <span key="oe-yield" data-testid={testId}>
      {text}
      {row.oe_yield != null && row.oe_basis_note ? (
        <span className="ml-1 text-role-caption text-subtle">{row.oe_basis_note}</span>
      ) : null}
    </span>
  );
}

export function SectorTable({
  data,
  open = true,
  onToggle,
  initialDebtNone = false,
}: {
  data: SectorTableData;
  open?: boolean;
  onToggle?: (id: string) => void;
  initialDebtNone?: boolean;
}) {
  const [sortKey, setSortKey] = useState<PeerSortKey>("oe_yield");
  const [userScope, setUserScope] = useState<SectorScope | null>(null);
  const [debtNone, setDebtNone] = useState(initialDebtNone);

  const hasSp1500 = data.scopes.sp1500 !== undefined;
  const effectiveScope: SectorScope = hasSp1500 ? (userScope ?? data.defaultScope) : "sp500";
  const { group, ownMissingNote } = data.scopes[effectiveScope] ?? data.scopes.sp500;
  const scopeToggle = renderScopeToggle(hasSp1500, effectiveScope, setUserScope);

  if (!group || group.rows.length === 0) {
    if (data.kind !== "slug") return null;
    return (
      <section className="mt-6 text-left">
        {scopeToggle ? <div className="mb-3">{scopeToggle}</div> : null}
        <p className="text-danger" role="alert" data-testid="sector-table-missing">
          No {indexLabel(effectiveScope)} sector or sub-industry matches this page.
        </p>
      </section>
    );
  }

  const current = data.current;
  const isFinancials = isFinancialsSector(group.sector);
  const effectiveDebtNone = debtNone && !isFinancials;
  const debtSummary = debtFilterSummary(group.rows, effectiveDebtNone);
  const shown = sortPeerRows(debtSummary.shown, sortKey);
  const toggleDebt = () => {
    const next = !debtNone;
    setDebtNone(next);
    if (data.kind === "slug") replaceDebtQuery(next);
  };
  const debtToggle = isFinancials ? null : renderDebtToggle(debtNone, toggleDebt, "sector-debt-toggle");
  const headerAriaSort: Array<"ascending" | "descending" | "none" | undefined> = [];
  const baseHeaders = SECTOR_TABLE_HEADERS.map((header) => {
    const key = header === "OE yield" ? "oe_yield" : header === "NI margin" ? "ni_margin" : null;
    if (!key) {
      headerAriaSort.push(undefined);
      return header;
    }
    const active = sortKey === key;
    headerAriaSort.push(active ? "descending" : "none");
    return (
      <Button
        key={header}
        type="button"
        variant="ghost"
        size="sm"
        onClick={() => setSortKey(key)}
        className={cn(
          "px-1 py-0 font-semibold",
          active ? "text-strong" : "text-muted hover:text-strong",
        )}
      >
        {header}
      </Button>
    );
  });
  const headers = effectiveScope === "sp1500" ? [...baseHeaders, "Index"] : baseHeaders;

  const rows = shown.map((row) => {
    const cells = [
      <TextLink
        key={row.ticker}
        href={`/${row.ticker}`}
        data-testid="sector-row-link"
        aria-current={row.ticker === current ? "true" : undefined}
        className={row.ticker === current ? "font-bold text-strong" : "text-body"}
      >
        {row.ticker}
      </TextLink>,
      ...sectorCells(row).map((text, i) => {
        if (i === OE_YIELD_CELL_INDEX) {
          return renderOeYieldCell(row, text, "sector-oe-yield");
        }
        if (i === PRICE_CELL_INDEX) {
          const cell = priceCell(row);
          return (
            <span key="price" data-testid="sector-price" title={cell.title ?? undefined}>
              {cell.amount}
              {cell.asOf ? <span className="ml-1 text-role-caption text-subtle">{cell.asOf}</span> : null}
            </span>
          );
        }
        if (i !== DEBT_CELL_INDEX) return text;
        const { title } = debtCell(row);
        return (
          <span
            key="de"
            data-testid="sector-de"
            title={title ?? undefined}
            className={debtCellClassName(title, text)}
          >
            {text}
          </span>
        );
      }),
    ];
    if (effectiveScope === "sp1500") {
      cells.push(row.index ? indexLabel(row.index) : "—");
    }
    return { kind: "data" as const, cells };
  });

  const widenHref =
    group.sector && effectiveScope === "sp1500"
      ? `${sectorHref(group.sector)}?index=sp1500`
      : group.sector
        ? sectorHref(group.sector)
        : null;
  const widen =
    group.level === "sub_industry" && group.sector && widenHref ? (
      <TextLink
        href={widenHref}
        data-testid="sector-widen-link"
        className="text-body"
      >
        Widen to {group.sector}
      </TextLink>
    ) : null;

  const Heading = data.kind === "slug" ? "h2" : "h3";

  return (
    <section className="mt-6 text-left" data-testid="sector-table" data-level={group.level}>
      <div className="flex flex-wrap items-center justify-between gap-2 mb-1">
        <Heading className="text-role-card text-body" data-testid="sector-table-heading">
          {onToggle ? (
            <DisclosureButton sectionId="sector" open={open} onToggle={onToggle}>
              {sectorTableHeading(data.kind, group, effectiveScope)}
            </DisclosureButton>
          ) : (
            sectorTableHeading(data.kind, group, effectiveScope)
          )}
        </Heading>
        {open && (debtToggle || scopeToggle) ? (
          <div className="flex flex-wrap items-center gap-2">
            {debtToggle}
            {scopeToggle}
          </div>
        ) : null}
      </div>
      {open ? (
        <>
          <p className="text-role-caption text-subtle mb-2" data-testid="sector-table-note">
            {effectiveDebtNone
              ? `${shown.length} of ${group.rows.length} names${data.priceAsOf ? ` · daily snapshot, prices as of ${data.priceAsOf}` : " · daily snapshot"}`
              : sectorTableNote(group, data.priceAsOf)}
            {widen ? <> · {widen}</> : null}
          </p>
          {effectiveDebtNone ? (
            <p className="text-role-caption text-subtle mb-2" data-testid="sector-debt-caveat">
              {debtCaveat(debtSummary.unknownExcluded)}
            </p>
          ) : null}
          {ownMissingNote ? (
            <p className="text-role-caption text-subtle mb-2" data-testid="sector-table-own-missing">
              {ownMissingNote}
            </p>
          ) : null}
          {effectiveDebtNone && shown.length === 0 ? (
            <p className="text-role-caption text-muted" data-testid="sector-debt-empty">
              No debt-free names in this group.
            </p>
          ) : (
            <DataTable headers={headers} headerAriaSort={headerAriaSort} rows={rows} />
          )}
        </>
      ) : null}
    </section>
  );
}

const SECTOR_TOP_HEADERS = ["Sector", "Ticker", "Name", "OE yield"];

export function SectorTopTable({
  data,
  initialScope = "sp500",
  initialDebtNone = false,
}: {
  data: SectorTopData | null;
  initialScope?: SectorScope;
  initialDebtNone?: boolean;
}) {
  const [userScope, setUserScope] = useState<SectorScope | null>(null);
  const [debtNone, setDebtNone] = useState(initialDebtNone);

  if (!data) {
    return (
      <section className="mt-6 text-left">
        <p className="text-danger" role="alert" data-testid="sector-top-missing">
          Screen snapshot is unavailable.
        </p>
      </section>
    );
  }

  const hasSp1500 = data.scopes.sp1500 !== undefined;
  const effectiveScope: SectorScope = hasSp1500 ? (userScope ?? initialScope) : "sp500";
  const debtView = data.debtNoneScopes[effectiveScope] ?? data.debtNoneScopes.sp500;
  const entries = debtNone
    ? debtView.entries
    : (data.scopes[effectiveScope] ?? data.scopes.sp500);
  const toggleDebt = () => {
    const next = !debtNone;
    setDebtNone(next);
    replaceDebtQuery(next);
  };
  const scopeToggle = renderScopeToggle(hasSp1500, effectiveScope, setUserScope);
  const debtToggle = renderDebtToggle(debtNone, toggleDebt, "sector-top-debt-toggle");

  const rows = entries.map(({ sector, href, top }) => ({
    kind: "data" as const,
    cells: [
      <TextLink
        key={sector}
        href={href}
        data-testid="sector-top-group-link"
        className="text-body"
      >
        {sector}
      </TextLink>,
      top ? (
        <TextLink
          key={top.ticker}
          href={`/${top.ticker}`}
          data-testid="sector-top-ticker-link"
          className="text-body"
        >
          {top.ticker}
        </TextLink>
      ) : (
        "—"
      ),
      top?.name ?? "—",
      top ? renderOeYieldCell(top, oeYieldCell(top), "sector-top-oe-yield") : "—",
    ],
  }));

  const priceNote = data.priceAsOf
    ? `daily snapshot, prices as of ${data.priceAsOf}`
    : "daily snapshot";

  return (
    <section className="mt-6 text-left" data-testid="sector-top-table">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-1">
        <h2 className="text-role-card text-body" data-testid="sector-top-heading">
          {indexLabel(effectiveScope)} · {entries.length} GICS sectors, by conservative OE yield
        </h2>
        <div className="flex flex-wrap items-center gap-2">
          {debtToggle}
          {scopeToggle}
        </div>
      </div>
      <p className="text-role-caption text-subtle mb-3" data-testid="sector-top-note">
        {debtNone ? `${debtView.debtFreeCount} of ${debtView.total} names · ${priceNote}` : priceNote}
      </p>
      {debtNone ? (
        <p className="text-role-caption text-subtle mb-3" data-testid="sector-top-debt-caveat">
          {debtCaveat(debtView.unknownExcluded)}
        </p>
      ) : null}
      <DataTable headers={SECTOR_TOP_HEADERS} rows={rows} />
    </section>
  );
}
