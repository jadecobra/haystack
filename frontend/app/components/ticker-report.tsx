import {
  Card,
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeaderCell,
  TableRow,
  TextLink,
} from ".";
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
      className="mb-6 space-y-4 md:space-y-6 text-left text-role-body text-body"
      data-testid="ticker-report"
    >
      <section data-testid="report-section-price">
        <Card variant="muted" className="space-y-3">
          <h3 className="text-role-card text-strong">Price is what I pay</h3>
          {price.price !== null && dollar.conservativeYield !== null ? (
            <p>
              A share of <span className="text-strong">{price.ticker}</span>{" "}
              earns{" "}
              <span className="font-semibold text-strong">
                {formatPct(dollar.conservativeYield)}
              </span>{" "}
              of its price in conservative owner earnings
              {dollar.conservativeBasis
                ? ` (based on its ${dollar.conservativeBasis})`
                : ""}{" "}
              at the last close of{" "}
              <span className="font-semibold text-strong">
                {formatUsd(price.price)}
              </span>
              .{paybackParts.length > 0 ? ` ${paybackParts.join(" ")}.` : ""}
            </p>
          ) : price.price !== null ? (
            <p>
              A share of <span className="text-strong">{displayName}</span>{" "}
              costs{" "}
              <span className="font-semibold text-strong">
                {formatUsd(price.price)}
              </span>
              {price.priceAsOf ? ` as of ${price.priceAsOf}` : ""}.
            </p>
          ) : (
            <p className="text-muted">
              Current share price is unavailable for {displayName}.
            </p>
          )}
          <p className="text-role-caption text-muted">
            Owner earnings yield turns a stock price back into an annual cash
            return I can compare to the 30-year U.S. Treasury bond.
          </p>
        </Card>
      </section>

      {business.blurb || (showSectorLink && business.sectorSlug) ? (
        <section data-testid="report-section-business">
          <Card variant="muted" className="space-y-3">
            <h3 className="text-role-card text-strong">
              What am I actually buying?
            </h3>
            {business.blurb ? (
              <p className="text-body" data-testid="report-business-blurb">
                {business.blurb}
              </p>
            ) : null}
            {showSectorLink && business.sectorSlug ? (
              <p className="text-role-caption text-muted">
                Sector:{" "}
                <TextLink
                  href={`/sector/${business.sectorSlug}`}
                  data-testid="report-sector-link"
                  className="text-body"
                >
                  {business.classification?.sector}
                </TextLink>
              </p>
            ) : null}
          </Card>
        </section>
      ) : null}

      <section data-testid="report-section-dollar">
        <Card variant="muted" className="space-y-3">
          <h3 className="text-role-card text-strong">
            How much is a dollar of {price.ticker} worth?
          </h3>
          <Table className="min-w-[26rem]">
            <TableHead>
              <TableRow>
                <TableHeaderCell scope="col">Measure</TableHeaderCell>
                <TableHeaderCell scope="col" bordered className="text-right">
                  Annual yield
                </TableHeaderCell>
                <TableHeaderCell scope="col" bordered className="text-right">
                  Payback (years)
                </TableHeaderCell>
                <TableHeaderCell scope="col" bordered>
                  Basis
                </TableHeaderCell>
              </TableRow>
            </TableHead>
            <TableBody>
              <TableRow variant="even">
                <TableCell>30-year Treasury yield</TableCell>
                <TableCell
                  bordered
                  numeric
                  className="text-right whitespace-nowrap"
                >
                  {formatTreasuryPct(dollar.treasuryPct)}
                </TableCell>
                <TableCell
                  bordered
                  numeric
                  className="text-right whitespace-nowrap"
                >
                  {formatYears(dollar.treasuryYears)}
                </TableCell>
                <TableCell bordered className="text-muted whitespace-nowrap">
                  {dollar.treasuryAsOf ? `As of ${dollar.treasuryAsOf}` : "—"}
                </TableCell>
              </TableRow>
              <TableRow variant="odd">
                <TableCell>{price.ticker} owner earnings (latest)</TableCell>
                <TableCell
                  bordered
                  numeric
                  className="text-right whitespace-nowrap"
                >
                  {formatPct(dollar.latestYield)}
                </TableCell>
                <TableCell
                  bordered
                  numeric
                  className="text-right whitespace-nowrap"
                >
                  {formatYears(dollar.latestPaybackYears)}
                </TableCell>
                <TableCell bordered className="text-muted whitespace-nowrap">
                  {dollar.latestFiscalYear
                    ? `${dollar.latestFiscalYear} 10-K`
                    : "—"}
                </TableCell>
              </TableRow>
              <TableRow variant="even">
                <TableCell>
                  {price.ticker} owner earnings ({avgLabel})
                </TableCell>
                <TableCell
                  bordered
                  numeric
                  className="text-right whitespace-nowrap"
                >
                  {formatPct(dollar.avgYield)}
                </TableCell>
                <TableCell
                  bordered
                  numeric
                  className="text-right whitespace-nowrap"
                >
                  {formatYears(dollar.avgPaybackYears)}
                </TableCell>
                <TableCell bordered className="text-muted whitespace-nowrap">
                  Up to {dollar.avgYears ?? 5} fiscal years
                </TableCell>
              </TableRow>
            </TableBody>
          </Table>
          <ul className="space-y-1 text-role-body text-body">
            {dollar.treasuryCentsPerDollar !== null ? (
              <li>
                <span className="font-medium text-strong">
                  30-year Treasury:
                </span>{" "}
                $1 pays {formatCents(dollar.treasuryCentsPerDollar)} a year
                {dollar.treasuryYears !== null
                  ? ` (${formatYears(dollar.treasuryYears)} years payback)`
                  : ""}
                .
              </li>
            ) : null}
            {dollar.conservativeCentsPerDollar !== null ? (
              <li>
                <span className="font-medium text-strong">
                  {displayName} at {formatUsd(price.price)}:
                </span>{" "}
                $1 buys {formatCents(dollar.conservativeCentsPerDollar)} of
                owner earnings a year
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
                <span className="font-medium text-strong">The gap:</span>{" "}
                {formatCents(Math.abs(dollar.spreadCentsPerDollar))}{" "}
                {dollar.spreadCentsPerDollar >= 0 ? "more" : "less"} cash per
                dollar each year than the 30-year Treasury.
              </li>
            ) : null}
          </ul>
        </Card>
      </section>

      <section data-testid="report-section-peers">
        <Card variant="muted" className="space-y-3">
          <h3 className="text-role-card text-strong">
            {peerCount > 0
              ? `How does ${price.ticker} stack up against its top ${peerCount} peers?`
              : `How does ${price.ticker} stack up?`}
          </h3>
          {peers.subIndustry || peers.group ? (
            <p className="text-role-caption text-muted">
              Peers in {peers.subIndustry ?? peers.group}
              {peers.total > peers.rows.length
                ? ` (showing ${peers.rows.length} of ${peers.total})`
                : ""}
              :
            </p>
          ) : null}
          {peersBasisNote ? (
            <p
              className="text-role-caption text-muted"
              data-testid="report-peers-basis"
            >
              {peersBasisNote}
            </p>
          ) : null}
          {peers.rows.length > 0 ? (
            <Table className="min-w-[34rem]">
              <TableHead>
                <TableRow>
                  <TableHeaderCell scope="col">Ticker</TableHeaderCell>
                  <TableHeaderCell scope="col" bordered>
                    Company
                  </TableHeaderCell>
                  <TableHeaderCell scope="col" bordered className="text-right">
                    Price
                  </TableHeaderCell>
                  <TableHeaderCell scope="col" bordered className="text-right">
                    Owner Earnings yield
                  </TableHeaderCell>
                  <TableHeaderCell scope="col" bordered>
                    Basis
                  </TableHeaderCell>
                  <TableHeaderCell scope="col" bordered className="text-right">
                    Payback (years)
                  </TableHeaderCell>
                  <TableHeaderCell scope="col" bordered className="text-right">
                    Debt/Equity
                  </TableHeaderCell>
                </TableRow>
              </TableHead>
              <TableBody>
                {peers.rows.map((row, index) => (
                  <TableRow
                    key={`${row.ticker}-${row.current ? "current" : "peer"}`}
                    variant={
                      row.current
                        ? "default"
                        : index % 2 === 0
                          ? "even"
                          : "odd"
                    }
                    aria-current={row.current ? "true" : undefined}
                    className={
                      row.current ? "bg-surface-hover font-semibold" : undefined
                    }
                  >
                    <TableCell className="whitespace-nowrap">
                      <TextLink
                        href={`/${row.ticker}`}
                        className={
                          row.current
                            ? "font-semibold text-strong"
                            : "text-body"
                        }
                      >
                        {row.ticker}
                      </TextLink>
                    </TableCell>
                    <TableCell bordered className="max-w-56 truncate">
                      {row.name ?? "—"}
                    </TableCell>
                    <TableCell
                      bordered
                      numeric
                      className="text-right whitespace-nowrap"
                    >
                      {formatUsd(row.price)}
                    </TableCell>
                    <TableCell
                      bordered
                      numeric
                      className="text-right whitespace-nowrap"
                    >
                      {formatPct(row.oeYieldCons)}
                    </TableCell>
                    <TableCell
                      bordered
                      className="text-muted whitespace-nowrap"
                    >
                      {row.oeYieldBasis ?? row.paybackBasis ?? "—"}
                    </TableCell>
                    <TableCell
                      bordered
                      numeric
                      className="text-right whitespace-nowrap"
                    >
                      {formatYears(row.paybackCons)}
                    </TableCell>
                    <TableCell
                      bordered
                      numeric
                      className="text-right whitespace-nowrap"
                    >
                      {formatDebt(row)}
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          ) : (
            <p className="text-role-caption text-muted">
              No peer comparison rows available.
            </p>
          )}
        </Card>
      </section>

      <section data-testid="report-section-history">
        <Card variant="muted" className="space-y-3">
          <h3 className="text-role-card text-strong">
            Year-end market price vs. Owner Earnings per share valuation
          </h3>
          {history.rows.length > 0 ? (
            <>
              {history.firstYear && history.lastYear ? (
                <p className="text-role-caption text-muted">
                  Treasury-implied value from {history.firstYear} to{" "}
                  {history.lastYear} 10-K filings (owner earnings per share
                  divided by the 30-year Treasury yield).
                </p>
              ) : null}
              <Table
                className={
                  showFiscalYearEndPrice ? "min-w-[34rem]" : "min-w-[26rem]"
                }
              >
                <TableHead>
                  <TableRow>
                    <TableHeaderCell scope="col">Fiscal year</TableHeaderCell>
                    <TableHeaderCell
                      scope="col"
                      bordered
                      className="text-right"
                    >
                      Owner Earnings / share
                    </TableHeaderCell>
                    <TableHeaderCell
                      scope="col"
                      bordered
                      className="text-right"
                    >
                      30-year Treasury yield
                    </TableHeaderCell>
                    <TableHeaderCell
                      scope="col"
                      bordered
                      className="text-right"
                    >
                      Implied value
                    </TableHeaderCell>
                    {showFiscalYearEndPrice ? (
                      <>
                        <TableHeaderCell
                          scope="col"
                          bordered
                          className="text-right"
                        >
                          Year-end price
                        </TableHeaderCell>
                        <TableHeaderCell
                          scope="col"
                          bordered
                          className="text-right"
                        >
                          Vs. implied
                        </TableHeaderCell>
                      </>
                    ) : null}
                  </TableRow>
                </TableHead>
                <TableBody>
                  {history.rows.map((row, index) => (
                    <TableRow
                      key={row.year}
                      variant={index % 2 === 0 ? "even" : "odd"}
                    >
                      <TableCell numeric className="whitespace-nowrap">
                        {row.year}
                      </TableCell>
                      <TableCell
                        bordered
                        numeric
                        className="text-right whitespace-nowrap"
                      >
                        {row.oePerShareDisplay ?? formatUsd(row.oePerShare)}
                      </TableCell>
                      <TableCell
                        bordered
                        numeric
                        className="text-right whitespace-nowrap"
                      >
                        {row.treasuryDisplay ??
                          formatTreasuryPct(row.treasuryPct)}
                      </TableCell>
                      <TableCell
                        bordered
                        numeric
                        className="text-right whitespace-nowrap"
                      >
                        {row.impliedValueDisplay ??
                          formatUsd(row.impliedValuePerShare)}
                      </TableCell>
                      {showFiscalYearEndPrice ? (
                        <>
                          <TableCell
                            bordered
                            numeric
                            className="text-right whitespace-nowrap"
                          >
                            {formatUsd(row.fiscalYearEndPrice)}
                          </TableCell>
                          <TableCell
                            bordered
                            numeric
                            className="text-right whitespace-nowrap"
                          >
                            {formatSignedPct(row.pctDiff)}
                          </TableCell>
                        </>
                      ) : null}
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </>
          ) : (
            <p className="text-role-caption text-muted">
              No multi-year history rows available.
            </p>
          )}
        </Card>
      </section>

      <section data-testid="report-section-value">
        <Card variant="muted" className="space-y-3">
          <h3 className="text-role-card text-strong">Value is what I get</h3>
          <ul className="space-y-1 text-role-body text-body">
            {price.price !== null &&
            dollar.conservativeCentsPerDollar !== null ? (
              <li>
                <span className="font-medium text-strong">
                  What I pay today:
                </span>{" "}
                {formatUsd(price.price)} buys{" "}
                {formatCents(dollar.conservativeCentsPerDollar)} of annual
                owner earnings per dollar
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
                <span className="font-medium text-strong">
                  Owner earnings trend:
                </span>{" "}
                Owner earnings per share is {value.oeTrend.trend} from{" "}
                {value.oeTrend.firstYear} to {value.oeTrend.lastYear}.
              </li>
            ) : null}
            {value.sharesOutstandingLatestDisplay ? (
              <li>
                <span className="font-medium text-strong">
                  Shares outstanding:
                </span>{" "}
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
                <span className="font-medium text-strong">
                  Debt per share:
                </span>{" "}
                {value.debtPerShareLatestDisplay} in the latest 10-K.
              </li>
            ) : null}
            {value.oeNote ? (
              <li className="text-role-caption text-muted">{value.oeNote}</li>
            ) : null}
            {value.oeBasisNote ? (
              <li className="text-role-caption text-muted">
                {value.oeBasisNote}
              </li>
            ) : null}
          </ul>
        </Card>
      </section>
    </div>
  );
}
