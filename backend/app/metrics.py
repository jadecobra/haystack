"""Locked MVP ratio / per-share table. Order and labels are the product contract."""

from __future__ import annotations

from datetime import date
from typing import Any, TypedDict

from app.tags import LABELED_CASH_TAGS

CASH_PER_SHARE = "Cash per Share"
RESTRICTED_CASH_LABEL = "incl. restricted"

LOCKED_GROUPS: list[dict[str, Any]] = [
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
            "Last Close Price / Revenue per Share",
        ],
    },
    {
        "id": "net_income",
        "title": "Net income",
        "labels": [
            "Net Income / Equity",
            "Net Income / Assets",
            "Net Income / Revenue",
            "Net Income / Total Liabilities",
            "Net Income / Debt",
        ],
    },
    {
        "id": "owner_earnings",
        "title": "Owner earnings",
        "labels": [
            "Owner Earnings / Equity",
            "Owner Earnings / Assets",
            "Owner Earnings / Revenue",
            "Owner Earnings / Total Liabilities",
            "Owner Earnings / Debt",
        ],
    },
    {
        "id": "payout",
        "title": "Payout",
        "labels": [
            "Dividends / Equity",
            "Dividends / Owner Earnings",
            "Dividends / Net Income",
        ],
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
            "Debt per Share",
        ],
    },
    {
        "id": "scale_and_rates",
        "title": "Scale & rates",
        "labels": [
            "Shares Outstanding",
            "30 Year Treasury (DGS30)",
            "Owner Earnings / 30 Year Treasury per Share",
        ],
    },
]

LOCKED_LABELS = [label for group in LOCKED_GROUPS for label in group["labels"]]
TREASURY_LABEL = "Owner Earnings / 30 Year Treasury per Share"


def groups_payload() -> list[dict[str, Any]]:
    return [
        {"id": g["id"], "title": g["title"], "labels": list(g["labels"])}
        for g in LOCKED_GROUPS
    ]

SCHEMA_VERSION = "9"

# Balance-sheet tags for net tangible asset value. A missing component tag is 0.
# A missing StockholdersEquity tag blanks the year. sources.py names the tag in gaps.
NTAV_COMPONENT_TAGS = (
    ("goodwill", "Goodwill"),
    ("intangibles_ex_goodwill", "IntangibleAssetsNetExcludingGoodwill"),
    ("preferred_stock", "PreferredStockValue"),
)
NTAV_EQUITY_KEY = "stockholders_equity"
NTAV_EQUITY_TAG = "StockholdersEquity"

_PERCENT_GROUP_IDS = frozenset({"net_income", "owner_earnings", "payout"})
PERCENT_LABELS = frozenset(
    label
    for group in LOCKED_GROUPS
    if group["id"] in _PERCENT_GROUP_IDS
    for label in group["labels"]
)

class StatementRow(TypedDict, total=False):
    """One fiscal year of mapped statement values.

    ``total=False`` because fixture and test rows omit keys; a missing key and
    a ``None`` value both leave the metric blank (see ``compute_year``).
    """

    revenue: float | None
    net_income: float | None
    equity: float | None
    assets: float | None
    total_liabilities: float | None
    debt: float | None
    owner_earnings: float | None
    dividends: float | None
    shares: float | None
    cash: float | None
    debt_state: str
    dividends_per_share: float | None
    cash_tag: str | None
    shares_basis_date: date | None
    stockholders_equity: float | None
    goodwill: float | None
    intangibles_ex_goodwill: float | None
    preferred_stock: float | None
    shares_source: str
    shares_note: str


FIELDS = (
    "revenue",
    "net_income",
    "equity",
    "assets",
    "total_liabilities",
    "debt",
    "owner_earnings",
    "dividends",
    "shares",
    "cash",
)


def _num(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _ratio(num: float | None, den: float | None) -> float | None:
    if num is None or den is None or den == 0:
        return None
    return num / den


def _fmt_pct(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value * 100:.1f}%"


def _fmt_money(value: float | None) -> str:
    if value is None:
        return "—"
    abs_v = abs(value)
    sign = "-" if value < 0 else ""
    if abs_v >= 1_000_000_000:
        return f"{sign}${abs_v / 1_000_000_000:.2f}B"
    if abs_v >= 1_000_000:
        return f"{sign}${abs_v / 1_000_000:.2f}M"
    return f"{sign}${abs_v:.2f}"


def _fmt_shares(value: float | None) -> str:
    if value is None:
        return "—"
    abs_v = abs(value)
    sign = "-" if value < 0 else ""
    if abs_v >= 1_000_000_000:
        return f"{sign}{abs_v / 1_000_000_000:.2f}B"
    if abs_v >= 1_000_000:
        return f"{sign}{abs_v / 1_000_000:.2f}M"
    return f"{sign}{abs_v:,.0f}"


def compute_year(
    stmt: StatementRow,
    treasury_yield: float | None,
    previous_close: float | None = None,
) -> dict[str, float | None]:
    s = {k: _num(stmt.get(k)) for k in FIELDS}
    shares = s["shares"]
    ni = s["net_income"]
    owner_earnings = s["owner_earnings"]
    div = s["dividends"]
    oe_ps = _ratio(owner_earnings, shares)
    cash_ps = _ratio(s["cash"], shares)
    revenue_ps = _ratio(s["revenue"], shares)
    div_ps = _num(stmt.get("dividends_per_share"))
    if div_ps is None:
        div_ps = _ratio(div, shares)
    ni_ps = _ratio(ni, shares)
    assets_ps = _ratio(s["assets"], shares)
    equity_ps = _ratio(s["equity"], shares)
    ntav_ps = _net_tangible_asset_value_per_share(stmt, shares)
    ty = _num(treasury_yield)
    close = _num(previous_close)
    return {
        "Net Income / Revenue": _ratio(ni, s["revenue"]),
        "Net Income / Equity": _ratio(ni, s["equity"]),
        "Net Income / Assets": _ratio(ni, s["assets"]),
        "Net Income / Total Liabilities": _ratio(ni, s["total_liabilities"]),
        "Net Income / Debt": _ratio(ni, s["debt"]),
        "Owner Earnings / Revenue": _ratio(owner_earnings, s["revenue"]),
        "Owner Earnings / Equity": _ratio(owner_earnings, s["equity"]),
        "Owner Earnings / Assets": _ratio(owner_earnings, s["assets"]),
        "Owner Earnings / Total Liabilities": _ratio(owner_earnings, s["total_liabilities"]),
        "Owner Earnings / Debt": _ratio(owner_earnings, s["debt"]),
        "Owner Earnings / Last Close Price": _ratio(oe_ps, close),
        "Cash per Share / Last Close Price": _ratio(cash_ps, close),
        "Revenue per Share / Last Close Price": _ratio(revenue_ps, close),
        "Dividends per Share / Last Close Price": _ratio(div_ps, close),
        "Net Income per Share / Last Close Price": _ratio(ni_ps, close),
        "Assets per Share / Last Close Price": _ratio(assets_ps, close),
        "Equity per Share / Last Close Price": _ratio(equity_ps, close),
        "Net Tangible Asset Value per Share / Last Close Price": _ratio(ntav_ps, close),
        "Last Close Price / Owner Earnings per Share": _ratio(close, oe_ps),
        "Last Close Price / Cash per Share": _ratio(close, cash_ps),
        "Last Close Price / Net Income per Share": _ratio(close, ni_ps),
        "Last Close Price / Equity per Share": _ratio(close, equity_ps),
        "Last Close Price / Assets per Share": _ratio(close, assets_ps),
        "Last Close Price / Revenue per Share": _ratio(close, revenue_ps),
        "Dividends / Net Income": _ratio(div, ni),
        "Dividends / Owner Earnings": _ratio(div, owner_earnings),
        "Dividends / Equity": _ratio(div, s["equity"]),
        "Shares Outstanding": shares,
        "Debt per Share": _ratio(s["debt"], shares),
        "Revenue per Share": revenue_ps,
        "Net Income per Share": ni_ps,
        "Owner Earnings per Share": oe_ps,
        "Dividends per Share": div_ps,
        "Equity per Share": equity_ps,
        "Net Tangible Asset Value per Share": ntav_ps,
        "Assets per Share": assets_ps,
        "Cash per Share": cash_ps,
        "Liabilities per Share": _ratio(s["total_liabilities"], shares),
        TREASURY_LABEL: _ratio(oe_ps, ty),
        "30 Year Treasury (DGS30)": ty,
    }


def _net_tangible_asset_value_per_share(
    stmt: StatementRow,
    shares: float | None,
) -> float | None:
    """StockholdersEquity minus goodwill, other intangibles, and preferred, per share.

    Keys omitted entirely (fixture rows) leave the year blank. A present null
    component tag counts as 0. A null StockholdersEquity blanks the year.
    """
    if NTAV_EQUITY_KEY not in stmt:
        return None
    equity = _num(stmt.get(NTAV_EQUITY_KEY))
    if equity is None:
        return None
    tangible = equity
    for key, _tag in NTAV_COMPONENT_TAGS:
        if key not in stmt:
            return None
        tangible -= _num(stmt.get(key)) or 0.0
    return _ratio(tangible, shares)


def _fmt_yield(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value * 100:.2f}%"


def _fmt_multiple(value: float | None) -> str:
    if value is None:
        return "—"
    return f"{value:.2f}x"


CLOSE_YIELD_LABELS = {
    "Owner Earnings / Last Close Price",
    "Cash per Share / Last Close Price",
    "Revenue per Share / Last Close Price",
    "Dividends per Share / Last Close Price",
    "Net Income per Share / Last Close Price",
    "Assets per Share / Last Close Price",
    "Equity per Share / Last Close Price",
    "Net Tangible Asset Value per Share / Last Close Price",
}

PRICE_MULTIPLE_LABELS = {
    "Last Close Price / Owner Earnings per Share",
    "Last Close Price / Cash per Share",
    "Last Close Price / Net Income per Share",
    "Last Close Price / Equity per Share",
    "Last Close Price / Assets per Share",
    "Last Close Price / Revenue per Share",
}


def format_cell(label: str, value: float | None) -> str:
    if label in CLOSE_YIELD_LABELS:
        return _fmt_yield(value)
    if label in PRICE_MULTIPLE_LABELS:
        return _fmt_multiple(value)
    if label in PERCENT_LABELS:
        return _fmt_pct(value)
    if label == "Shares Outstanding":
        return _fmt_shares(value)
    if label == "30 Year Treasury (DGS30)":
        return _fmt_yield(value)
    return _fmt_money(value)


def build_table(
    years: list[int],
    statements: dict[int, StatementRow],
    treasury_by_year: dict[int, float] | None = None,
    previous_close: float | None = None,
) -> list[dict[str, Any]]:
    treasury_by_year = treasury_by_year or {}
    computed: dict[int, dict[str, float | None]] = {}
    for year in years:
        computed[year] = compute_year(
            statements.get(year, {}),
            treasury_by_year.get(year),
            previous_close,
        )
    rows = []
    for label in LOCKED_LABELS:
        raw = {str(year): computed[year].get(label) for year in years}
        values = {}
        for year in years:
            text = format_cell(label, raw[str(year)])
            stmt = statements.get(year) or {}
            if (
                label == CASH_PER_SHARE
                and text != "—"
                and stmt.get("cash_tag") in LABELED_CASH_TAGS
            ):
                text = f"{text} {RESTRICTED_CASH_LABEL}"
            values[str(year)] = text
        rows.append({"metric": label, "values": values, "raw": raw})
    return rows
