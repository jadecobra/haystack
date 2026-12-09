/** Snapshot of backend/app/metrics.py LOCKED_GROUPS. Parity pinned by backend/tests/test_docs_contract.py. */
export type LockedGroup = {
  id: string;
  title: string;
  labels: readonly string[];
};

export const LOCKED_GROUPS: readonly LockedGroup[] = [
  {
    "id": "yield_vs_last_close",
    "title": "Yield vs last close",
    "labels": [
      "Owner Earnings / Last Close Price",
      "Cash per Share / Last Close Price",
      "Dividends per Share / Last Close Price",
      "Net Income per Share / Last Close Price",
      "Equity per Share / Last Close Price",
      "Net Tangible Asset Value per Share / Last Close Price",
      "Assets per Share / Last Close Price",
      "Revenue per Share / Last Close Price",
      "Last Close Price / Owner Earnings per Share",
      "Last Close Price / Cash per Share",
      "Last Close Price / Net Income per Share",
      "Last Close Price / Equity per Share",
      "Last Close Price / Assets per Share",
      "Last Close Price / Revenue per Share"
    ]
  },
  {
    "id": "net_income",
    "title": "Net income",
    "labels": [
      "Net Income / Equity",
      "Net Income / Assets",
      "Net Income / Revenue",
      "Net Income / Total Liabilities",
      "Net Income / Debt"
    ]
  },
  {
    "id": "owner_earnings",
    "title": "Owner earnings",
    "labels": [
      "Owner Earnings / Equity",
      "Owner Earnings / Assets",
      "Owner Earnings / Revenue",
      "Owner Earnings / Total Liabilities",
      "Owner Earnings / Debt"
    ]
  },
  {
    "id": "payout",
    "title": "Payout",
    "labels": [
      "Dividends / Equity",
      "Dividends / Owner Earnings",
      "Dividends / Net Income"
    ]
  },
  {
    "id": "per_share",
    "title": "Per share",
    "labels": [
      "Owner Earnings per Share",
      "Cash per Share",
      "Dividends per Share",
      "Net Income per Share",
      "Equity per Share",
      "Net Tangible Asset Value per Share",
      "Assets per Share",
      "Revenue per Share",
      "Liabilities per Share",
      "Debt per Share"
    ]
  },
  {
    "id": "scale_and_rates",
    "title": "Scale & rates",
    "labels": [
      "Shares Outstanding",
      "30 Year Treasury (DGS30)",
      "Owner Earnings / 30 Year Treasury per Share"
    ]
  }
];
