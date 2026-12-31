import Link from "next/link";
import {
  peersSnapshotNote,
  type TickerReport as TickerReportModel,
  type TickerReportPeerRow,
} from "../../lib/tickerReport";

export type TickerReportProps = {
  report: TickerReportModel;
};

function formatUsd(value: number | null): string {
  return value === null ? "—" : `$${value.toFixed(2)}`;
}

function formatPct(value: number | null): string {
  return value === null ? "—" : `${(value * 100).toFixed(1)}%`;
}

function formatSignedPct(value: number | null): string {
  if (value === null) return "—";
  const pct = value * 100;
  return `${pct >= 0 ? "+" : ""}${pct.toFixed(1)}%`;
}

function formatTreasuryPct(value: number | null): string {
  return value === null ? "—" : `${value.toFixed(2)}%`;
}

function formatYears(value: number | null): string {
  return value === null ? "—" : value.toFixed(1);
}

function formatCents(value: number | null): string {
  return value === null ? "—" : `${value.toFixed(1)} cents`;
}

function formatDebt(row: TickerReportPeerRow): string {
  switch (row.debtState) {
    case "zero":
      return "0 (no debt)";
    case "n/a":
      return "—";
    case "positive":
      return row.debtToEquity === null ? "—" : row.debtToEquity.toFixed(2);
    default:
      return "—";
  }
}

export function TickerReport({ report }: TickerReportProps) {
  const { price, business, dollar, peers, history, value } = report;
  const displayName = price.companyName ?? price.ticker;
  const showSectorLink =
    business.classification?.scheme === "gics" &&
    business.sectorSlug !== null &&
    Boolean(business.classification.sector);
  const showFiscalYearEndPrice = history.rows.some(
    (row) => row.fiscalYearEndPrice !== null,
  );
  const peerCount = peers.rows.filter((row) => !row.current).length;
  const peersBasisNote = peersSnapshotNote({ price, peers });
  const avgLabel =
    dollar.avgYears !== null ? `${dollar.avgYears}y avg` : "5y avg";
  const paybackParts: string[] = [];
  if (dollar.conservativePaybackYears !== null) {
    const basisPart = dollar.conservativeBasis
      ? ` (${dollar.conservativeBasis})`
      : "";
    const latestPart =
      dollar.latestPaybackYears !== null &&
      dollar.conservativeBasis !== "latest"
        ? ` (about ${formatYears(dollar.latestPaybackYears)} years from latest owner earnings)`
        : "";
    paybackParts.push(
      `I get my money back in about ${formatYears(dollar.conservativePaybackYears)} years${basisPart}${latestPart}`,
    );
    if (dollar.treasuryYears !== null) {
      paybackParts[paybackParts.length - 1] +=
        ` versus about ${formatYears(dollar.treasuryYears)} years at the 30-year Treasury`;
    }
  }

  return (
    <div
      className="mb-6 space-y-5 text-left text-sm text-zinc-300"
      data-testid="ticker-report"
    >
      <section
        className="rounded-card border border-edge p-4"
        data-testid="report-section-price"
      >
        <h3 className="text-base font-semibold text-zinc-100 mb-2">
          Price is what I pay
        </h3>
        {price.price !== null && dollar.conservativeYield !== null ? (
          <p className="mb-2">
            A share of <span className="text-zinc-100">{price.ticker}</span>{" "}
            earns{" "}
            <span className="font-semibold text-zinc-100">
              {formatPct(dollar.conservativeYield)}
            </span>{" "}
            of its price in conservative owner earnings
            {dollar.conservativeBasis
              ? ` (based on its ${dollar.conservativeBasis})`
              : ""}{" "}
            at the last close of{" "}
            <span className="font-semibold text-zinc-100">
              {formatUsd(price.price)}
            </span>
            .{paybackParts.length > 0 ? ` ${paybackParts.join(" ")}.` : ""}
          </p>
        ) : price.price !== null ? (
          <p className="mb-2">
            A share of <span className="text-zinc-100">{displayName}</span>{" "}
            costs{" "}
            <span className="font-semibold text-zinc-100">
              {formatUsd(price.price)}
            </span>
            {price.priceAsOf ? ` as of ${price.priceAsOf}` : ""}.
          </p>
        ) : (
          <p className="mb-2 text-zinc-400">
            Current share price is unavailable for {displayName}.
          </p>
        )}
        <p className="text-zinc-400">
          Owner earnings yield turns a stock price back into an annual cash
          return I can compare to the 30-year U.S. Treasury bond.
        </p>
      </section>

      {business.blurb || (showSectorLink && business.sectorSlug) ? (
        <section
          className="rounded-card border border-edge p-4"
          data-testid="report-section-business"
        >
          <h3 className="text-base font-semibold text-zinc-100 mb-2">
            What am I actually buying?
          </h3>
          {business.blurb ? (
            <p className="text-zinc-300" data-testid="report-business-blurb">
              {business.blurb}
            </p>
          ) : null}
          {showSectorLink && business.sectorSlug ? (
            <p className={business.blurb ? "mt-2 text-zinc-400" : "text-zinc-400"}>
              Sector:{" "}
              <Link
                href={`/sector/${business.sectorSlug}`}
                data-testid="report-sector-link"
                className="underline underline-offset-4 text-zinc-200 hover:text-white"
              >
                {business.classification?.sector}
              </Link>
            </p>
          ) : null}
        </section>
      ) : null}

      <section
        className="rounded-card border border-edge p-4"
        data-testid="report-section-dollar"
      >
        <h3 className="text-base font-semibold text-zinc-100 mb-2">
          How much is a dollar of {price.ticker} worth?
        </h3>
        <div className="overflow-x-auto">
          <table className="w-full min-w-[26rem] text-sm border-separate border-spacing-0">
            <thead>
              <tr className="border-b border-edge text-zinc-400">
                <th scope="col" className="py-2 pr-3 text-left font-semibold border-b border-edge">
                  Measure
                </th>
                <th scope="col" className="py-2 px-3 text-right font-semibold border-b border-edge whitespace-nowrap">
                  Annual yield
                </th>
                <th scope="col" className="py-2 px-3 text-right font-semibold border-b border-edge whitespace-nowrap">
                  Payback (years)
                </th>
                <th scope="col" className="py-2 pl-3 text-left font-semibold border-b border-edge whitespace-nowrap">
                  Basis
                </th>
              </tr>
            </thead>
            <tbody>
              <tr>
                <td className="py-2 pr-3 border-b border-edge/50">
                  30-year Treasury yield
                </td>
                <td className="py-2 px-3 text-right tabular-nums border-b border-edge/50 whitespace-nowrap">
                  {formatTreasuryPct(dollar.treasuryPct)}
                </td>
                <td className="py-2 px-3 text-right tabular-nums border-b border-edge/50 whitespace-nowrap">
                  {formatYears(dollar.treasuryYears)}
                </td>
                <td className="py-2 pl-3 text-zinc-400 border-b border-edge/50 whitespace-nowrap">
                  {dollar.treasuryAsOf ? `As of ${dollar.treasuryAsOf}` : "—"}
                </td>
              </tr>
              <tr>
                <td className="py-2 pr-3 border-b border-edge/50">
                  {price.ticker} owner earnings (latest)
                </td>
                <td className="py-2 px-3 text-right tabular-nums border-b border-edge/50 whitespace-nowrap">
                  {formatPct(dollar.latestYield)}
                </td>
                <td className="py-2 px-3 text-right tabular-nums border-b border-edge/50 whitespace-nowrap">
                  {formatYears(dollar.latestPaybackYears)}
                </td>
                <td className="py-2 pl-3 text-zinc-400 border-b border-edge/50 whitespace-nowrap">
                  {dollar.latestFiscalYear
                    ? `${dollar.latestFiscalYear} 10-K`
                    : "—"}
                </td>
              </tr>
              <tr>
                <td className="py-2 pr-3">
                  {price.ticker} owner earnings ({avgLabel})
                </td>
                <td className="py-2 px-3 text-right tabular-nums whitespace-nowrap">
                  {formatPct(dollar.avgYield)}
                </td>
                <td className="py-2 px-3 text-right tabular-nums whitespace-nowrap">
                  {formatYears(dollar.avgPaybackYears)}
                </td>
                <td className="py-2 pl-3 text-zinc-400 whitespace-nowrap">
                  Up to {dollar.avgYears ?? 5} fiscal years
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <ul className="mt-3 space-y-1 text-zinc-300">
          {dollar.treasuryCentsPerDollar !== null ? (
            <li>
              <span className="text-zinc-100">30-year Treasury:</span> $1 pays{" "}
              {formatCents(dollar.treasuryCentsPerDollar)} a year
              {dollar.treasuryYears !== null
                ? ` (${formatYears(dollar.treasuryYears)} years payback)`
                : ""}
              .
            </li>
          ) : null}
          {dollar.conservativeCentsPerDollar !== null ? (
            <li>
              <span className="text-zinc-100">
                {displayName} at {formatUsd(price.price)}:
              </span>{" "}
              $1 buys {formatCents(dollar.conservativeCentsPerDollar)} of owner
              earnings a year
              {dollar.conservativeBasis
                ? ` (${dollar.conservativeBasis} basis)`
                : ""}
              {dollar.conservativeOePerShare !== null
                ? `, about ${formatUsd(dollar.conservativeOePerShare)} per share`
                : ""}
              .
            </li>
          ) : null}
          {dollar.spreadCentsPerDollar !== null ? (
            <li>
              <span className="text-zinc-100">The gap:</span>{" "}
              {formatCents(Math.abs(dollar.spreadCentsPerDollar))}{" "}
              {dollar.spreadCentsPerDollar >= 0 ? "more" : "less"} cash per
              dollar each year than the 30-year Treasury.
            </li>
          ) : null}
        </ul>
      </section>

      <section
        className="rounded-card border border-edge p-4"
        data-testid="report-section-peers"
      >
        <h3 className="text-base font-semibold text-zinc-100 mb-2">
          {peerCount > 0
            ? `How does ${price.ticker} stack up against its top ${peerCount} peers?`
            : `How does ${price.ticker} stack up?`}
        </h3>
        {peers.subIndustry || peers.group ? (
          <p className="mb-2 text-zinc-400">
            Peers in {peers.subIndustry ?? peers.group}
            {peers.total > peers.rows.length
              ? ` (showing ${peers.rows.length} of ${peers.total})`
              : ""}
            :
          </p>
        ) : null}
        {peersBasisNote ? (
          <p className="mb-2 text-zinc-400" data-testid="report-peers-basis">
            {peersBasisNote}
          </p>
        ) : null}
        {peers.rows.length > 0 ? (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[34rem] text-sm border-separate border-spacing-0">
              <thead>
                <tr className="text-zinc-400">
                  <th scope="col" className="py-2 pr-3 text-left font-semibold border-b border-edge whitespace-nowrap">
                    Ticker
                  </th>
                  <th scope="col" className="py-2 px-3 text-left font-semibold border-b border-edge">
                    Company
                  </th>
                  <th scope="col" className="py-2 px-3 text-right font-semibold border-b border-edge whitespace-nowrap">
                    Price
                  </th>
                  <th scope="col" className="py-2 px-3 text-right font-semibold border-b border-edge whitespace-nowrap">
                    Owner Earnings yield
                  </th>
                  <th scope="col" className="py-2 px-3 text-left font-semibold border-b border-edge whitespace-nowrap">
                    Basis
                  </th>
                  <th scope="col" className="py-2 px-3 text-right font-semibold border-b border-edge whitespace-nowrap">
                    Payback (years)
                  </th>
                  <th scope="col" className="py-2 pl-3 text-right font-semibold border-b border-edge whitespace-nowrap">
                    Debt/Equity
                  </th>
                </tr>
              </thead>
              <tbody>
                {peers.rows.map((row) => (
                  <tr
                    key={`${row.ticker}-${row.current ? "current" : "peer"}`}
                    className={
                      row.current ? "bg-zinc-800/70 font-semibold" : undefined
                    }
                  >
                    <td className="py-2 pr-3 border-b border-edge/50 whitespace-nowrap">
                      <Link
                        href={`/${row.ticker}`}
                        className="underline underline-offset-4 text-zinc-200 hover:text-white"
                      >
                        {row.ticker}
                      </Link>
                    </td>
                    <td className="py-2 px-3 border-b border-edge/50 max-w-[14rem] truncate">
                      {row.name ?? "—"}
                    </td>
                    <td className="py-2 px-3 text-right tabular-nums border-b border-edge/50 whitespace-nowrap">
                      {formatUsd(row.price)}
                    </td>
                    <td className="py-2 px-3 text-right tabular-nums border-b border-edge/50 whitespace-nowrap">
                      {formatPct(row.oeYieldCons)}
                    </td>
                    <td className="py-2 px-3 text-zinc-400 border-b border-edge/50 whitespace-nowrap">
                      {row.oeYieldBasis ?? row.paybackBasis ?? "—"}
                    </td>
                    <td className="py-2 px-3 text-right tabular-nums border-b border-edge/50 whitespace-nowrap">
                      {formatYears(row.paybackCons)}
                    </td>
                    <td className="py-2 pl-3 text-right tabular-nums border-b border-edge/50 whitespace-nowrap">
                      {formatDebt(row)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="text-zinc-400">No peer comparison rows available.</p>
        )}
      </section>

      <section
        className="rounded-card border border-edge p-4"
        data-testid="report-section-history"
      >
        <h3 className="text-base font-semibold text-zinc-100 mb-2">
          Year-end market price vs. Owner Earnings per share valuation
        </h3>
        {history.rows.length > 0 ? (
          <>
            {history.firstYear && history.lastYear ? (
              <p className="mb-2 text-zinc-400">
                Treasury-implied value from {history.firstYear} to{" "}
                {history.lastYear} 10-K filings (owner earnings per share
                divided by the 30-year Treasury yield).
              </p>
            ) : null}
            <div className="overflow-x-auto">
              <table
                className={`w-full ${
                  showFiscalYearEndPrice ? "min-w-[34rem]" : "min-w-[26rem]"
                } text-sm border-separate border-spacing-0`}
              >
                <thead>
                  <tr className="text-zinc-400">
                    <th scope="col" className="py-2 pr-3 text-left font-semibold border-b border-edge whitespace-nowrap">
                      Fiscal year
                    </th>
                    <th scope="col" className="py-2 px-3 text-right font-semibold border-b border-edge whitespace-nowrap">
                      Owner Earnings / share
                    </th>
                    <th scope="col" className="py-2 px-3 text-right font-semibold border-b border-edge whitespace-nowrap">
                      30-year Treasury yield
                    </th>
                    <th scope="col" className="py-2 px-3 text-right font-semibold border-b border-edge whitespace-nowrap">
                      Implied value
                    </th>
                    {showFiscalYearEndPrice ? (
                      <>
                        <th scope="col" className="py-2 px-3 text-right font-semibold border-b border-edge whitespace-nowrap">
                          Year-end price
                        </th>
                        <th scope="col" className="py-2 pl-3 text-right font-semibold border-b border-edge whitespace-nowrap">
                          Vs. implied
                        </th>
                      </>
                    ) : null}
                  </tr>
                </thead>
                <tbody>
                  {history.rows.map((row) => (
                    <tr key={row.year}>
                      <td className="py-2 pr-3 border-b border-edge/50 tabular-nums whitespace-nowrap">
                        {row.year}
                      </td>
                      <td className="py-2 px-3 text-right border-b border-edge/50 tabular-nums whitespace-nowrap">
                        {row.oePerShareDisplay ?? formatUsd(row.oePerShare)}
                      </td>
                      <td className="py-2 px-3 text-right border-b border-edge/50 tabular-nums whitespace-nowrap">
                        {row.treasuryDisplay ??
                          formatTreasuryPct(row.treasuryPct)}
                      </td>
                      <td className="py-2 px-3 text-right border-b border-edge/50 tabular-nums whitespace-nowrap">
                        {row.impliedValueDisplay ??
                          formatUsd(row.impliedValuePerShare)}
                      </td>
                      {showFiscalYearEndPrice ? (
                        <>
                          <td className="py-2 px-3 text-right border-b border-edge/50 tabular-nums whitespace-nowrap">
                            {formatUsd(row.fiscalYearEndPrice)}
                          </td>
                          <td className="py-2 pl-3 text-right border-b border-edge/50 tabular-nums whitespace-nowrap">
                            {formatSignedPct(row.pctDiff)}
                          </td>
                        </>
                      ) : null}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        ) : (
          <p className="text-zinc-400">No multi-year history rows available.</p>
        )}
      </section>

      <section
        className="rounded-card border border-edge p-4"
        data-testid="report-section-value"
      >
        <h3 className="text-base font-semibold text-zinc-100 mb-2">
          Value is what I get
        </h3>
        <ul className="space-y-1 text-zinc-300">
          {price.price !== null && dollar.conservativeCentsPerDollar !== null ? (
            <li>
              <span className="text-zinc-100">What I pay today:</span>{" "}
              {formatUsd(price.price)} buys{" "}
              {formatCents(dollar.conservativeCentsPerDollar)} of annual owner
              earnings per dollar
              {dollar.conservativeBasis
                ? ` (${dollar.conservativeBasis})`
                : ""}
              {dollar.conservativePaybackYears !== null
                ? `, a ${formatYears(dollar.conservativePaybackYears)}-year wait at a flat pace`
                : ""}
              .
            </li>
          ) : null}
          {value.oeTrend ? (
            <li>
              <span className="text-zinc-100">Owner earnings trend:</span>{" "}
              Owner earnings per share is {value.oeTrend.trend} from{" "}
              {value.oeTrend.firstYear} to {value.oeTrend.lastYear}.
            </li>
          ) : null}
          {value.sharesOutstandingLatestDisplay ? (
            <li>
              <span className="text-zinc-100">Shares outstanding:</span>{" "}
              {value.sharesOutstandingFirstDisplay &&
              value.sharesOutstandingFirstDisplay !==
                value.sharesOutstandingLatestDisplay
                ? `${value.sharesOutstandingFirstDisplay} to ${value.sharesOutstandingLatestDisplay}`
                : value.sharesOutstandingLatestDisplay}
              .
            </li>
          ) : null}
          {value.debtPerShareLatestDisplay ? (
            <li>
              <span className="text-zinc-100">Debt per share:</span>{" "}
              {value.debtPerShareLatestDisplay} in the latest 10-K.
            </li>
          ) : null}
          {value.oeNote ? (
            <li className="text-zinc-400">{value.oeNote}</li>
          ) : null}
          {value.oeBasisNote ? (
            <li className="text-zinc-400">{value.oeBasisNote}</li>
          ) : null}
        </ul>
      </section>
    </div>
  );
}
