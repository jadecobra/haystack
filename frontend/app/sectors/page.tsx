import type { Metadata } from "next";
import { Suspense } from "react";
import { parseDebtNone } from "@/lib/debtFilter";
import { indexLabel, parseSectorScope, sectorTopData, type SectorScope } from "@/lib/sectorTable";
import { PageShell, TextLink } from "../components";
import { SectorTopTable } from "../sector-table";
import { loadScreenSnapshot } from "../utils/screen-snapshot";

type SearchParams = { index?: string | string[]; debt?: string | string[] };

export const metadata: Metadata = {
  title: "Top by GICS sector · S&P owner-earnings yield - LongMuch",
  description:
    "Top conservative owner-earnings yield name in each of the 11 GICS sectors from the daily screen snapshot.",
};

async function TopBySectorTable({
  initialScope,
  initialDebtNone,
}: {
  initialScope: SectorScope;
  initialDebtNone: boolean;
}) {
  const loaded = await loadScreenSnapshot();
  return (
    <SectorTopTable
      data={loaded ? sectorTopData(loaded.snap) : null}
      initialScope={initialScope}
      initialDebtNone={initialDebtNone}
    />
  );
}

export default async function SectorsPage({
  searchParams,
}: {
  searchParams: Promise<SearchParams>;
}) {
  const query = await searchParams;
  const rawIndex = Array.isArray(query.index) ? query.index[0] ?? null : query.index ?? null;
  const rawDebt = Array.isArray(query.debt) ? query.debt[0] ?? null : query.debt ?? null;
  const initialScope = parseSectorScope(rawIndex) ?? "sp500";
  const initialDebtNone = parseDebtNone(rawDebt);
  const screenHref = initialScope === "sp1500" ? "/screen?index=sp1500" : "/screen";

  return (
    <PageShell maxWidth="wide" textAlign="start">
      <p className="mb-6 text-sm text-zinc-500">
        <TextLink href="/">Back to LongMuch</TextLink>
        {" · "}
        <TextLink href={screenHref}>{indexLabel(initialScope)} screen</TextLink>
        {" · "}
        <TextLink href="/backtest">Backtest</TextLink>
      </p>
      <h1 className="text-3xl sm:text-5xl font-bold tracking-tighter mb-4">Top by GICS sector</h1>
      <p className="text-zinc-400 mb-6 text-sm sm:text-base">
        One top name per GICS sector, ranked by conservative owner-earnings yield from the daily
        screen snapshot.
      </p>
      <Suspense
        fallback={<p className="text-zinc-400" data-testid="sector-top-loading">Working…</p>}
      >
        <TopBySectorTable initialScope={initialScope} initialDebtNone={initialDebtNone} />
      </Suspense>
    </PageShell>
  );
}
