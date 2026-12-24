import type { SectorRow } from "./sectorTable";

export const FINANCIALS_SECTOR = "Financials";

export function parseDebtNone(raw: string | null | undefined): boolean {
  return raw?.trim().toLowerCase() === "none";
}

export function isDebtFree(row: Pick<SectorRow, "debt_state">): boolean {
  return row.debt_state === "zero";
}

export function isFinancialsSector(sector: string | null | undefined): boolean {
  return sector === FINANCIALS_SECTOR;
}

export function debtCaveat(unknownExcluded: number): string {
  return `debt-free per reported XBRL; ${unknownExcluded} unknown excluded; financials excluded`;
}

export function debtFilterSummary<T extends Pick<SectorRow, "debt_state">>(
  rows: readonly T[],
  debtNone: boolean,
): { shown: T[]; total: number; unknownExcluded: number } {
  const unknownExcluded = rows.filter((row) => row.debt_state === "unknown").length;
  return {
    shown: debtNone ? rows.filter(isDebtFree) : [...rows],
    total: rows.length,
    unknownExcluded,
  };
}
