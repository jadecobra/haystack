import {
  sliceSnapshotByIndex,
  type DebtState,
  type IndexId,
  type ScreenIndex,
  type SectorSnapshot,
} from "@/lib/sectorTable";
import { listUnranked, type UnrankedName } from "@/lib/unranked";

export const SCREEN_INDEXES: ScreenIndex[] = ["sp500", "sp400", "sp600", "sp1500"];

/** One priced /screen row: the cells and filter keys the table reads. */
export type ScreenRow = {
  ticker: string;
  name: string | null;
  oe_yield: number | null;
  oe_basis_note: string | null;
  oe_per_share: number | null;
  price: number;
  fy: number | null;
  index: IndexId | null;
  sector: string | null;
  sic: number | null;
  debt_state: DebtState;
};

/** Per-index counts and not-ranked names. */
export type ScreenTier = {
  excludedCount: number;
  skipped: number | null;
  unranked: UnrankedName[];
};

/** Priced rows once, plus a tier for each index the snapshot covers. */
export type ScreenModel = {
  universe: ScreenIndex;
  rows: ScreenRow[];
  tiers: Partial<Record<ScreenIndex, ScreenTier>>;
  priceAsOf: string | null;
  builtAt: string | null;
  caveat: string | null;
  stale: boolean;
  error: string | null;
  sicNames: Record<string, string>;
};

/** Null when the snapshot has no priced rows. */
export function buildScreenModel(raw: unknown, snap: SectorSnapshot): ScreenModel | null {
  const rows: ScreenRow[] = [];
  for (const row of snap.rows) {
    if (row.price == null) continue;
    rows.push({
      ticker: row.ticker,
      name: row.name,
      oe_yield: row.oe_yield,
      oe_basis_note: row.oe_basis_note ?? null,
      oe_per_share: row.oe_per_share ?? null,
      price: row.price,
      fy: row.fy,
      index: row.index ?? null,
      sector: row.sector,
      sic: row.sic ?? null,
      debt_state: row.debt_state,
    });
  }
  if (rows.length === 0) return null;

  const tiers: Partial<Record<ScreenIndex, ScreenTier>> = {};
  for (const index of snap.universe === "sp1500" ? SCREEN_INDEXES : [snap.universe]) {
    const slice = sliceSnapshotByIndex(snap, index);
    tiers[index] = {
      excludedCount: slice.excluded.length,
      skipped: slice.skipped ?? null,
      unranked:
        index !== "sp1500" && snap.universe !== index
          ? listUnranked(raw, index)
          : listUnranked(raw),
    };
  }

  return {
    universe: snap.universe,
    rows,
    tiers,
    priceAsOf: snap.priceAsOf,
    builtAt: snap.builtAt,
    caveat: snap.caveat ?? null,
    stale: snap.stale === true,
    error: snap.error ?? null,
    sicNames: snap.sicNames ?? {},
  };
}

export function tierRows(model: ScreenModel, index: ScreenIndex): ScreenRow[] {
  if (index === "sp1500" || model.universe === index) return model.rows;
  return model.rows.filter((row) => row.index === index);
}
