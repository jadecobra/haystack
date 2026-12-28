"""Offline backtest: top conservative OE yield per GICS group vs S&P 500."""

from __future__ import annotations

import argparse
import itertools
import json
import math
import sys
import time
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

import httpx

from app import classification, edgar, quote, screen, sp1500_map

_YAHOO_CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache" / "yahoo_chart"
_DEFAULT_OUTPUT_PATH = Path(__file__).resolve().parent.parent / "data" / "backtest-oe-yield.json"
_SMOKE_OUTPUT_PATH = Path(__file__).resolve().parent.parent / ".cache" / "backtest-smoke.json"
_UA = "LongMuch/1.0 (contact@longmuch.local)"
_NY_TZ = ZoneInfo("America/New_York")
MIN_HOLD_YEARS = 10
MIN_ANNUAL_OE_YEARS = 3
MIN_GROUP_COVERAGE_RATIO = 6 / 11

SUB_INDUSTRY_TO_INDUSTRY_GROUP: dict[str, str] = {
    "Integrated Oil & Gas": "Energy",
    "Oil & Gas Equipment & Services": "Energy",
    "Oil & Gas Exploration & Production": "Energy",
    "Oil & Gas Refining & Marketing": "Energy",
    "Oil & Gas Storage & Transportation": "Energy",
    "Commodity Chemicals": "Materials",
    "Construction Materials": "Materials",
    "Copper": "Materials",
    "Fertilizers & Agricultural Chemicals": "Materials",
    "Gold": "Materials",
    "Industrial Gases": "Materials",
    "Metal, Glass & Plastic Containers": "Materials",
    "Paper & Plastic Packaging Products & Materials": "Materials",
    "Specialty Chemicals": "Materials",
    "Steel": "Materials",
    "Aerospace & Defense": "Capital Goods",
    "Agricultural & Farm Machinery": "Capital Goods",
    "Building Products": "Capital Goods",
    "Construction & Engineering": "Capital Goods",
    "Construction Machinery & Heavy Transportation Equipment": "Capital Goods",
    "Electrical Components & Equipment": "Capital Goods",
    "Heavy Electrical Equipment": "Capital Goods",
    "Industrial Conglomerates": "Capital Goods",
    "Industrial Machinery & Supplies & Components": "Capital Goods",
    "Trading Companies & Distributors": "Capital Goods",
    "Data Processing & Outsourced Services": "Commercial & Professional Services",
    "Diversified Support Services": "Commercial & Professional Services",
    "Environmental & Facilities Services": "Commercial & Professional Services",
    "Human Resource & Employment Services": "Commercial & Professional Services",
    "Research & Consulting Services": "Commercial & Professional Services",
    "Air Freight & Logistics": "Transportation",
    "Cargo Ground Transportation": "Transportation",
    "Passenger Airlines": "Transportation",
    "Passenger Ground Transportation": "Transportation",
    "Rail Transportation": "Transportation",
    "Automobile Manufacturers": "Automobiles & Components",
    "Automotive Parts & Equipment": "Automobiles & Components",
    "Apparel, Accessories & Luxury Goods": "Consumer Durables & Apparel",
    "Consumer Electronics": "Consumer Durables & Apparel",
    "Footwear": "Consumer Durables & Apparel",
    "Homebuilding": "Consumer Durables & Apparel",
    "Leisure Products": "Consumer Durables & Apparel",
    "Casinos & Gaming": "Consumer Services",
    "Hotels, Resorts & Cruise Lines": "Consumer Services",
    "Restaurants": "Consumer Services",
    "Specialized Consumer Services": "Consumer Services",
    "Apparel Retail": "Consumer Discretionary Distribution & Retail",
    "Automotive Retail": "Consumer Discretionary Distribution & Retail",
    "Broadline Retail": "Consumer Discretionary Distribution & Retail",
    "Computer & Electronics Retail": "Consumer Discretionary Distribution & Retail",
    "Distributors": "Consumer Discretionary Distribution & Retail",
    "Home Improvement Retail": "Consumer Discretionary Distribution & Retail",
    "Homefurnishing Retail": "Consumer Discretionary Distribution & Retail",
    "Other Specialty Retail": "Consumer Discretionary Distribution & Retail",
    "Consumer Staples Merchandise Retail": "Consumer Staples Distribution & Retail",
    "Food Distributors": "Consumer Staples Distribution & Retail",
    "Food Retail": "Consumer Staples Distribution & Retail",
    "Agricultural Products & Services": "Food, Beverage & Tobacco",
    "Distillers & Vintners": "Food, Beverage & Tobacco",
    "Packaged Foods & Meats": "Food, Beverage & Tobacco",
    "Soft Drinks & Non-alcoholic Beverages": "Food, Beverage & Tobacco",
    "Tobacco": "Food, Beverage & Tobacco",
    "Household Products": "Household & Personal Products",
    "Personal Care Products": "Household & Personal Products",
    "Health Care Distributors": "Health Care Equipment & Services",
    "Health Care Equipment": "Health Care Equipment & Services",
    "Health Care Facilities": "Health Care Equipment & Services",
    "Health Care Services": "Health Care Equipment & Services",
    "Health Care Supplies": "Health Care Equipment & Services",
    "Health Care Technology": "Health Care Equipment & Services",
    "Managed Health Care": "Health Care Equipment & Services",
    "Biotechnology": "Pharmaceuticals, Biotechnology & Life Sciences",
    "Life Sciences Tools & Services": "Pharmaceuticals, Biotechnology & Life Sciences",
    "Pharmaceuticals": "Pharmaceuticals, Biotechnology & Life Sciences",
    "Diversified Banks": "Banks",
    "Regional Banks": "Banks",
    "Asset Management & Custody Banks": "Financial Services",
    "Consumer Finance": "Financial Services",
    "Financial Exchanges & Data": "Financial Services",
    "Investment Banking & Brokerage": "Financial Services",
    "Multi-Sector Holdings": "Financial Services",
    "Transaction & Payment Processing Services": "Financial Services",
    "Insurance Brokers": "Insurance",
    "Life & Health Insurance": "Insurance",
    "Multi-line Insurance": "Insurance",
    "Property & Casualty Insurance": "Insurance",
    "Reinsurance": "Insurance",
    "Application Software": "Software & Services",
    "IT Consulting & Other Services": "Software & Services",
    "Internet Services & Infrastructure": "Software & Services",
    "Systems Software": "Software & Services",
    "Communications Equipment": "Technology Hardware & Equipment",
    "Electronic Components": "Technology Hardware & Equipment",
    "Electronic Equipment & Instruments": "Technology Hardware & Equipment",
    "Electronic Manufacturing Services": "Technology Hardware & Equipment",
    "Technology Distributors": "Technology Hardware & Equipment",
    "Technology Hardware, Storage & Peripherals": "Technology Hardware & Equipment",
    "Semiconductor Materials & Equipment": "Semiconductors & Semiconductor Equipment",
    "Semiconductors": "Semiconductors & Semiconductor Equipment",
    "Integrated Telecommunication Services": "Telecommunication Services",
    "Wireless Telecommunication Services": "Telecommunication Services",
    "Advertising": "Media & Entertainment",
    "Broadcasting": "Media & Entertainment",
    "Cable & Satellite": "Media & Entertainment",
    "Interactive Home Entertainment": "Media & Entertainment",
    "Interactive Media & Services": "Media & Entertainment",
    "Movies & Entertainment": "Media & Entertainment",
    "Publishing": "Media & Entertainment",
    "Electric Utilities": "Utilities",
    "Gas Utilities": "Utilities",
    "Independent Power Producers & Energy Traders": "Utilities",
    "Multi-Utilities": "Utilities",
    "Water Utilities": "Utilities",
    "Data Center REITs": "Equity Real Estate Investment Trusts (REITs)",
    "Health Care REITs": "Equity Real Estate Investment Trusts (REITs)",
    "Hotel & Resort REITs": "Equity Real Estate Investment Trusts (REITs)",
    "Industrial REITs": "Equity Real Estate Investment Trusts (REITs)",
    "Multi-Family Residential REITs": "Equity Real Estate Investment Trusts (REITs)",
    "Office REITs": "Equity Real Estate Investment Trusts (REITs)",
    "Other Specialized REITs": "Equity Real Estate Investment Trusts (REITs)",
    "Retail REITs": "Equity Real Estate Investment Trusts (REITs)",
    "Self-Storage REITs": "Equity Real Estate Investment Trusts (REITs)",
    "Single-Family Residential REITs": "Equity Real Estate Investment Trusts (REITs)",
    "Telecom Tower REITs": "Equity Real Estate Investment Trusts (REITs)",
    "Timber REITs": "Equity Real Estate Investment Trusts (REITs)",
    "Real Estate Services": "Real Estate Management & Development",
}

CAVEATS: list[str] = [
    "Survivorship bias: universe is today's S&P 500 constituents from Wikipedia; delisted names are missing, which favors the strategy and the equal-weight baseline.",
    "Classification bias: GICS sector and sub_industry are today's classifications; a company may have changed groups over time.",
    "Benchmark cost: SPY has a 0.09% annual expense ratio, slightly below the true S&P 500 total return index.",
    "Friction ignored: trading costs, taxes, and slippage are not modeled.",
    "Not enough data for a significance test: fewer than 20 annual periods are too few for statistical significance.",
]


@dataclass(frozen=True)
class PriceHistory:
    ticker: str
    dates: list[date]
    closes: dict[date, float]
    adjcloses: dict[date, float]
    splits: list[quote.Split]


@dataclass(frozen=True)
class TickerEval:
    ticker: str
    sector: str
    industry_group: str
    oe_yield_cons: float
    price_on_d: float
    filing_dates_used: list[str]
    debt_state: str = "unknown"
    financial: bool = False


def _yahoo_symbol(symbol: str) -> str:
    return symbol.upper().strip().replace(".", "-")


def industry_group_for(sector: str, sub_industry: str | None) -> str:
    """Map GICS sub_industry to its 25-group GICS industry group, falling back to sector."""
    if sub_industry and sub_industry in SUB_INDUSTRY_TO_INDUSTRY_GROUP:
        return SUB_INDUSTRY_TO_INDUSTRY_GROUP[sub_industry]
    return sector


def fetch_yahoo_chart(
    ticker: str,
    *,
    cache_dir: Path = _YAHOO_CACHE_DIR,
    use_cache: bool = True,
) -> dict[str, Any]:
    """Fetch Yahoo chart history (1d, period1=0..now, div|split) with disk cache."""
    symbol = ticker.upper().strip()
    cache_dir.mkdir(parents=True, exist_ok=True)
    cache_path = cache_dir / f"{symbol}.json"
    if use_cache and cache_path.is_file():
        return json.loads(cache_path.read_text(encoding="utf-8"))

    y_sym = _yahoo_symbol(symbol)
    params: dict[str, str | int] = {
        "period1": 0,
        "period2": int(time.time()),
        "interval": "1d",
        "events": "div|split",
    }
    last_exc: Exception | None = None
    for host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com"):
        url = f"https:// {host}/v8/finance/chart/{y_sym}".replace(" ", "")
        try:
            with httpx.Client(timeout=20.0, headers={"User-Agent": _UA}) as client:
                resp = client.get(url, params=params)
                resp.raise_for_status()
                payload = resp.json()
            results = (payload.get("chart") or {}).get("result") or []
            if not results:
                raise ValueError(f"Empty chart result for {symbol}")
            granularity = (results[0].get("meta") or {}).get("dataGranularity")
            if granularity != "1d":
                raise ValueError(f"Expected 1d granularity for {symbol}, got {granularity}")
            tmp = cache_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload), encoding="utf-8")
            tmp.replace(cache_path)
            return payload
        except (httpx.HTTPError, ValueError, json.JSONDecodeError) as exc:
            last_exc = exc
            time.sleep(0.3)
    assert last_exc is not None
    raise last_exc


def parse_yahoo_chart(ticker: str, payload: dict[str, Any]) -> PriceHistory:
    """Parse Yahoo chart JSON into daily closes, adjusted closes, and split events."""
    results = (payload.get("chart") or {}).get("result") or []
    if not results:
        raise ValueError(f"Missing chart result for {ticker}")
    res = results[0]
    timestamps = res.get("timestamp") or []
    indicators = res.get("indicators") or {}
    quote_list = indicators.get("quote") or []
    adj_list = indicators.get("adjclose") or []
    raw_closes = (quote_list[0].get("close") if quote_list else None) or []
    raw_adj = (adj_list[0].get("adjclose") if adj_list else None) or raw_closes

    closes: dict[date, float] = {}
    adjcloses: dict[date, float] = {}
    for idx, ts in enumerate(timestamps):
        if ts is None or isinstance(ts, bool):
            continue
        d = datetime.fromtimestamp(int(ts), tz=_NY_TZ).date()
        c = raw_closes[idx] if idx < len(raw_closes) else None
        a = raw_adj[idx] if idx < len(raw_adj) else None
        if isinstance(c, (int, float)) and not isinstance(c, bool) and math.isfinite(c) and c > 0:
            closes[d] = float(c)
        if isinstance(a, (int, float)) and not isinstance(a, bool) and math.isfinite(a) and a > 0:
            adjcloses[d] = float(a)

    splits = quote._parse_yahoo_splits(payload)
    dates = sorted(set(closes) | set(adjcloses))
    return PriceHistory(
        ticker=ticker.upper().strip(),
        dates=dates,
        closes=closes,
        adjcloses=adjcloses,
        splits=splits,
    )


def unadjusted_price_on_date(history: PriceHistory, d: date) -> float | None:
    """Recover unadjusted close on date D by undoing splits dated after D."""
    close = history.closes.get(d)
    if close is None or close <= 0:
        return None
    factor = 1.0
    for split in history.splits:
        if split.ex_date > d and split.ratio > 0 and math.isfinite(split.ratio):
            factor *= split.ratio
    return close * factor


def filter_companyfacts_by_date(companyfacts: dict[str, Any], as_of: date) -> dict[str, Any]:
    """Drop every companyfacts fact with filed date after as_of."""
    cutoff = as_of.isoformat()
    facts = companyfacts.get("facts") or {}
    filtered_facts: dict[str, Any] = {}
    for taxonomy, tags in facts.items():
        if not isinstance(tags, dict):
            continue
        filtered_tags: dict[str, Any] = {}
        for tag, meta in tags.items():
            if not isinstance(meta, dict):
                continue
            units = meta.get("units") or {}
            if not isinstance(units, dict):
                continue
            filtered_units: dict[str, list[dict[str, Any]]] = {}
            for unit_name, entries in units.items():
                if not isinstance(entries, list):
                    continue
                kept = [
                    entry
                    for entry in entries
                    if isinstance(entry, dict)
                    and isinstance(entry.get("filed"), str)
                    and entry["filed"][:10] <= cutoff
                ]
                if kept:
                    filtered_units[unit_name] = kept
            if filtered_units:
                filtered_tags[tag] = {**meta, "units": filtered_units}
        if filtered_tags:
            filtered_facts[taxonomy] = filtered_tags
    out = dict(companyfacts)
    out.pop(edgar._LATEST_FILED_KEY, None)
    out["facts"] = filtered_facts
    return out


def _filing_dates_for_window(companyfacts: dict[str, Any], window: list[int]) -> list[str]:
    target_years = set(window)
    us_gaap = (companyfacts.get("facts") or {}).get("us-gaap") or {}
    dates: set[str] = set()
    for meta in us_gaap.values():
        if not isinstance(meta, dict):
            continue
        for entries in (meta.get("units") or {}).values():
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                fy = entry.get("fy")
                filed = entry.get("filed")
                if isinstance(fy, int) and fy in target_years and isinstance(filed, str):
                    dates.add(filed[:10])
    return sorted(dates)


def evaluate_ticker_at_date(
    ticker: str,
    companyfacts: dict[str, Any],
    history: PriceHistory,
    as_of: date,
    *,
    sector: str,
    industry_group: str,
    financial: bool,
) -> TickerEval | None:
    """Compute point-in-time conservative OE yield for a ticker on date as_of."""
    price = unadjusted_price_on_date(history, as_of)
    if price is None or price <= 0:
        return None

    filtered = filter_companyfacts_by_date(companyfacts, as_of)
    us_gaap = (filtered.get("facts") or {}).get("us-gaap") or {}
    if not us_gaap:
        return None

    try:
        years, statements = edgar.map_companyfacts_to_statements(
            filtered, financial=financial
        )
    except ValueError:
        return None

    splits_to_d = [s for s in history.splits if s.ex_date <= as_of]
    edgar.apply_market_splits(
        statements, splits_to_d, basis=edgar.latest_filed(filtered)
    )

    oe_years = [
        y
        for y in years
        if statements[y].get("owner_earnings") is not None
        and statements[y].get("shares") not in (None, 0)
    ]
    if len(oe_years) < MIN_ANNUAL_OE_YEARS:
        return None

    window = screen._window_years(years, limit=5)
    oe_ps = screen._mean_oe_per_share(window, statements)
    if oe_ps is None:
        return None
    latest_stmt = statements.get(window[0]) or {}
    _debt, debt_state = screen._debt_for_row(latest_stmt)
    cols = screen.sector_columns(
        statements,
        years=window,
        price=price,
        oe_per_share=oe_ps,
        debt_state=debt_state,
    )
    oe_yield_cons = cols.get("oe_yield_cons")
    if oe_yield_cons is None or not math.isfinite(float(oe_yield_cons)):
        return None

    return TickerEval(
        ticker=ticker,
        sector=sector,
        industry_group=industry_group,
        oe_yield_cons=float(oe_yield_cons),
        price_on_d=price,
        filing_dates_used=_filing_dates_for_window(filtered, window),
        debt_state=debt_state,
        financial=financial,
    )


def first_trading_day_on_or_after(trading_dates: list[date], target: date) -> date | None:
    """Return the first date in sorted trading_dates >= target."""
    for d in trading_dates:
        if d >= target:
            return d
    return None


def april_rebalance_dates(trading_dates: list[date], start_year: int) -> list[date]:
    """Return the first trading day on or after April 1 for each year from start_year."""
    if not trading_dates:
        return []
    last_year = trading_dates[-1].year
    out: list[date] = []
    for yr in range(start_year, last_year + 1):
        d = first_trading_day_on_or_after(trading_dates, date(yr, 4, 1))
        if d is not None:
            out.append(d)
    return out


def compute_cagr(nav_start: float, nav_end: float, years: int) -> float:
    """Compute annualized compound growth rate over `years` periods."""
    if years <= 0 or nav_start <= 0 or nav_end <= 0:
        raise ValueError("Invalid inputs for CAGR")
    return (nav_end / nav_start) ** (1.0 / years) - 1.0


def compute_max_drawdown(nav_series: list[float]) -> float:
    """Compute maximum peak-to-trough drawdown (<= 0.0) from a NAV series."""
    if not nav_series:
        return 0.0
    peak = nav_series[0]
    max_dd = 0.0
    for val in nav_series:
        peak = max(peak, val)
        if peak > 0:
            dd = val / peak - 1.0
            max_dd = min(max_dd, dd)
    return max_dd


def meets_group_coverage(eligible_groups: int, total_groups: int) -> bool:
    """Return True when eligible_groups meets the shared minimum coverage ratio."""
    return total_groups > 0 and (eligible_groups / total_groups) >= MIN_GROUP_COVERAGE_RATIO


def _build_caveats(
    sector_excluded: list[dict[str, Any]],
    ind_excluded: list[dict[str, Any]],
) -> list[str]:
    caveats = list(CAVEATS)
    for label, excluded in (("sector", sector_excluded), ("industry_group", ind_excluded)):
        if excluded:
            details = ", ".join(
                f"{row['year']} ({row['eligible_groups']}/{row['total_groups']} groups)"
                for row in excluded
            )
            caveats.append(
                f"Coverage exclusion ({label}): excluded {details} "
                f"for being below the {MIN_GROUP_COVERAGE_RATIO:.1%} minimum group coverage ratio."
            )
        else:
            caveats.append(
                f"Coverage rule ({label}): all candidate hold years met the "
                f"{MIN_GROUP_COVERAGE_RATIO:.1%} minimum group coverage ratio."
            )
    return caveats


def select_group_picks(
    eligible: list[TickerEval],
    *,
    group_field: Literal["sector", "industry_group"],
    all_groups: list[str],
    no_debt_only: bool = False,
) -> tuple[dict[str, TickerEval], list[str], dict[str, float]]:
    """Pick top conservative OE yield per group; skip empty groups; weights sum to 1.

    With no_debt_only, only non-financial names with debt_state "zero" compete.
    Each pick then weighs 1/len(all_groups) and the unfilled slots stay in cash.
    """
    if no_debt_only:
        eligible = [ev for ev in eligible if ev.debt_state == "zero" and not ev.financial]
    by_group: dict[str, list[TickerEval]] = {}
    for ev in eligible:
        key = getattr(ev, group_field)
        by_group.setdefault(key, []).append(ev)

    picks: dict[str, TickerEval] = {}
    skipped: list[str] = []
    for grp in sorted(all_groups):
        candidates = by_group.get(grp)
        if not candidates:
            skipped.append(grp)
            continue
        best = max(candidates, key=lambda e: (e.oe_yield_cons, e.ticker))
        picks[grp] = best

    if not picks:
        return {}, skipped, {}
    w = 1.0 / (len(all_groups) if no_debt_only else len(picks))
    weights = {ev.ticker: w for ev in picks.values()}
    return picks, skipped, weights


def _require_adjclose(history: PriceHistory, d: date) -> float:
    val = history.adjcloses.get(d)
    if val is None or val <= 0:
        raise RuntimeError(f"Missing end-of-hold price for {history.ticker} on {d.isoformat()}")
    return val


def _daily_basket_nav(
    weights: dict[str, float],
    histories: dict[str, PriceHistory],
    hold_dates: list[date],
    d_start: date,
    d_end: date,
    start_nav: float,
) -> tuple[list[float], float]:
    """Compute daily NAV values over hold_dates and exact hold-period return."""
    start_prices = {t: _require_adjclose(histories[t], d_start) for t in weights}
    end_prices = {t: _require_adjclose(histories[t], d_end) for t in weights}
    last_prices = dict(start_prices)
    cash = 1.0 - sum(weights.values())
    if abs(cash) < 1e-12:
        cash = 0.0

    daily_nav: list[float] = []
    for d in hold_dates:
        port_rel = cash
        for t, w in weights.items():
            px = histories[t].adjcloses.get(d)
            if px is not None and px > 0:
                last_prices[t] = px
            port_rel += w * (last_prices[t] / start_prices[t])
        daily_nav.append(start_nav * port_rel)

    hold_return = sum(w * (end_prices[t] / start_prices[t] - 1.0) for t, w in weights.items())
    return daily_nav, hold_return


def simulate_backtest(
    *,
    evals_by_date: dict[date, list[TickerEval]],
    rebalance_dates: list[date],
    price_histories: dict[str, PriceHistory],
    group_field: Literal["sector", "industry_group"],
    all_groups: list[str],
    no_debt_only: bool = False,
) -> dict[str, Any]:
    """Run the annual April-1 backtest simulation from precomputed evaluations."""
    if len(rebalance_dates) < 2:
        raise ValueError("Need at least 2 rebalance dates for 1 hold period")
    spy = price_histories["SPY"]

    port_nav = 1.0
    base_nav = 1.0
    spy_nav = 1.0
    port_daily: list[float] = [1.0]
    base_daily: list[float] = [1.0]
    spy_daily: list[float] = [1.0]

    port_annual: list[float] = []
    spy_annual: list[float] = []
    yearly_rows: list[dict[str, Any]] = []
    excluded_years: list[dict[str, Any]] = []
    picks_log: list[dict[str, Any]] = []
    group_returns: dict[str, list[float]] = {g: [] for g in all_groups}
    group_spy_returns: dict[str, list[float]] = {g: [] for g in all_groups}
    group_picks_by_year: dict[str, dict[str, str]] = {g: {} for g in all_groups}

    for d_start, d_end in itertools.pairwise(rebalance_dates):
        eligible = evals_by_date.get(d_start, [])
        if no_debt_only:
            eligible = [ev for ev in eligible if ev.debt_state == "zero" and not ev.financial]
        picks, skipped, port_weights = select_group_picks(
            eligible, group_field=group_field, all_groups=all_groups, no_debt_only=no_debt_only
        )
        covered = len(picks) >= 1 if no_debt_only else meets_group_coverage(len(picks), len(all_groups))
        if not covered:
            excluded_years.append(
                {
                    "year": d_start.year,
                    "start_date": d_start.isoformat(),
                    "end_date": d_end.isoformat(),
                    "eligible_count": len(eligible),
                    "eligible_groups": len(picks),
                    "total_groups": len(all_groups),
                    "reason": (
                        f"eligible groups {len(picks)}/{len(all_groups)} "
                        f"below {MIN_GROUP_COVERAGE_RATIO:.1%} minimum coverage"
                    ),
                }
            )
            continue
        base_weights = {ev.ticker: 1.0 / len(eligible) for ev in eligible}

        hold_dates = [d for d in spy.dates if d_start < d <= d_end]
        p_seg, p_ret = _daily_basket_nav(
            port_weights, price_histories, hold_dates, d_start, d_end, port_nav
        )
        b_seg, b_ret = _daily_basket_nav(
            base_weights, price_histories, hold_dates, d_start, d_end, base_nav
        )
        s_seg, s_ret = _daily_basket_nav(
            {"SPY": 1.0}, price_histories, hold_dates, d_start, d_end, spy_nav
        )

        port_daily.extend(p_seg)
        base_daily.extend(b_seg)
        spy_daily.extend(s_seg)
        port_nav *= 1.0 + p_ret
        base_nav *= 1.0 + b_ret
        spy_nav *= 1.0 + s_ret
        port_annual.append(p_ret)
        spy_annual.append(s_ret)

        for grp, ev in picks.items():
            h = price_histories[ev.ticker]
            g_ret = _require_adjclose(h, d_end) / _require_adjclose(h, d_start) - 1.0
            group_returns[grp].append(g_ret)
            group_spy_returns[grp].append(s_ret)
            group_picks_by_year[grp][str(d_start.year)] = ev.ticker
            picks_log.append(
                {
                    "year": d_start.year,
                    "rebalance_date": d_start.isoformat(),
                    "group": grp,
                    "ticker": ev.ticker,
                    "oe_yield_cons": round(ev.oe_yield_cons, 6),
                    "price_on_d": round(ev.price_on_d, 4),
                    "filing_dates_used": ev.filing_dates_used,
                    "hold_return": round(g_ret, 6),
                }
            )

        yearly_rows.append(
            {
                "year": d_start.year,
                "start_date": d_start.isoformat(),
                "end_date": d_end.isoformat(),
                "portfolio_return": round(p_ret, 6),
                "spy_return": round(s_ret, 6),
                "baseline_return": round(b_ret, 6),
                "excess_return": round(p_ret - s_ret, 6),
                "beat_spy": p_ret > s_ret,
                "eligible_count": len(eligible),
                "picks_count": len(picks),
                **(
                    {"cash_weight": round(1.0 - sum(port_weights.values()), 6)}
                    if no_debt_only
                    else {}
                ),
                "skipped_groups": skipped,
            }
        )

    hold_years = len(port_annual)
    if hold_years == 0:
        raise RuntimeError("No hold years met the minimum group coverage requirement")
    portfolio_cagr = compute_cagr(1.0, port_nav, hold_years)
    spy_cagr = compute_cagr(1.0, spy_nav, hold_years)
    baseline_cagr = compute_cagr(1.0, base_nav, hold_years)
    hit_rate = sum(1 for p, s in zip(port_annual, spy_annual, strict=True) if p > s) / hold_years

    per_group: dict[str, Any] = {}
    for grp in sorted(all_groups):
        rets = group_returns[grp]
        spys = group_spy_returns[grp]
        if not rets:
            per_group[grp] = {
                "cagr": None,
                "hit_rate": None,
                "years_held": 0,
                "picks_by_year": {},
            }
            continue
        nav = 1.0
        for r in rets:
            nav *= 1.0 + r
        grp_cagr = compute_cagr(1.0, nav, len(rets))
        grp_hit = sum(1 for r, s in zip(rets, spys, strict=True) if r > s) / len(rets)
        per_group[grp] = {
            "cagr": round(grp_cagr, 6),
            "hit_rate": round(grp_hit, 6),
            "years_held": len(rets),
            "picks_by_year": group_picks_by_year[grp],
        }

    return {
        "first_rebalance_date": yearly_rows[0]["start_date"],
        "last_rebalance_date": yearly_rows[-1]["end_date"],
        "hold_years": hold_years,
        "excluded_years": excluded_years,
        "portfolio_cagr": round(portfolio_cagr, 6),
        "spy_cagr": round(spy_cagr, 6),
        "baseline_cagr": round(baseline_cagr, 6),
        "excess_cagr": round(portfolio_cagr - spy_cagr, 6),
        "max_drawdown": {
            "portfolio": round(compute_max_drawdown(port_daily), 6),
            "spy": round(compute_max_drawdown(spy_daily), 6),
            "baseline": round(compute_max_drawdown(base_daily), 6),
        },
        "hit_rate": round(hit_rate, 6),
        "yearly": yearly_rows,
        "per_group": per_group,
        "picks_log": picks_log,
    }


def _count_dividends(payload: dict[str, Any]) -> int:
    results = (payload.get("chart") or {}).get("result") or []
    if not results:
        return 0
    events = results[0].get("events") or {}
    divs = events.get("dividends") or {}
    return len(divs) if isinstance(divs, dict) else 0


def _count_bars(payload: dict[str, Any]) -> int:
    results = (payload.get("chart") or {}).get("result") or []
    if not results:
        return 0
    return len(results[0].get("timestamp") or [])


def run_probe(limit: int = 20) -> int:
    """Step 0 Yahoo chart probe for SPY plus 20 S&P 500 tickers."""
    constituents = sp1500_map.load_constituents()
    sp500_tickers = sorted(t for t, c in constituents.items() if c.index == "sp500")[:limit]
    targets = ["SPY", *sp500_tickers]
    failures = 0
    spy_ok = False
    for idx, ticker in enumerate(targets):
        if idx > 0:
            time.sleep(0.15)
        try:
            payload = fetch_yahoo_chart(ticker)
            divs = _count_dividends(payload)
            bars = _count_bars(payload)
            if bars == 0:
                raise ValueError("0 price bars")
            if ticker == "SPY":
                spy_ok = True
            print(f"{ticker}: ok (bars={bars}, dividends={divs})")
        except (httpx.HTTPError, ValueError, json.JSONDecodeError, OSError) as exc:
            if ticker != "SPY":
                failures += 1
            print(f"{ticker}: fail ({exc})")
    fail_rate = failures / len(sp500_tickers) if sp500_tickers else 1.0
    print(f"Summary: spy_ok={spy_ok}, ticker_failures={failures}/{len(sp500_tickers)} ({fail_rate:.1%})")
    if not spy_ok or fail_rate > 0.05:
        return 1
    return 0


def _load_ticker_companyfacts(ticker: str) -> dict[str, Any]:
    cik = edgar.resolve_cik(ticker)
    payload = edgar.fetch_companyfacts(cik)
    for pred in edgar.predecessor_ciks(cik):
        try:
            payload = edgar.merge_predecessor_facts(payload, edgar.fetch_companyfacts(pred))
        except (httpx.HTTPError, ValueError, json.JSONDecodeError, OSError) as exc:
            print(f"{ticker} predecessor {pred}: skipped ({exc})", file=sys.stderr)
    return payload


def run_backtest(*, limit: int | None = None, output_path: Path | None = None) -> dict[str, Any]:
    """Fetch EDGAR + Yahoo data, run sector & industry_group backtests, and write JSON."""
    constituents = sp1500_map.load_constituents()
    sp500 = {t: c for t, c in constituents.items() if c.index == "sp500"}
    tickers = sorted(sp500)
    if limit is not None:
        tickers = tickers[:limit]

    spy_history = parse_yahoo_chart("SPY", fetch_yahoo_chart("SPY"))
    candidate_dates = april_rebalance_dates(spy_history.dates, 2009)
    price_histories: dict[str, PriceHistory] = {"SPY": spy_history}
    evals_by_date: dict[date, list[TickerEval]] = {d: [] for d in candidate_dates}

    for idx, ticker in enumerate(tickers):
        c_entry = sp500[ticker]
        sector = c_entry.sector
        ind_group = industry_group_for(sector, c_entry.sub_industry)
        financial = classification.is_financial_company(ticker)
        try:
            history = parse_yahoo_chart(ticker, fetch_yahoo_chart(ticker))
            companyfacts = _load_ticker_companyfacts(ticker)
        except (httpx.HTTPError, ValueError, json.JSONDecodeError, OSError) as exc:
            print(f"[{idx + 1}/{len(tickers)}] {ticker}: skipped ({exc})", file=sys.stderr)
            continue

        price_histories[ticker] = history
        for d in candidate_dates:
            ev = evaluate_ticker_at_date(
                ticker,
                companyfacts,
                history,
                d,
                sector=sector,
                industry_group=ind_group,
                financial=financial,
            )
            if ev is not None:
                evals_by_date[d].append(ev)

    active_dates = [d for d in candidate_dates if evals_by_date[d]]
    if len(active_dates) < 2:
        raise RuntimeError("Insufficient rebalance dates with eligible names")
    first_idx = candidate_dates.index(active_dates[0])
    rebalance_dates = candidate_dates[first_idx:]

    all_sectors = sorted({c.sector for c in sp500.values()})
    all_industry_groups = sorted(
        {industry_group_for(c.sector, c.sub_industry) for c in sp500.values()}
    )

    sector_res = simulate_backtest(
        evals_by_date=evals_by_date,
        rebalance_dates=rebalance_dates,
        price_histories=price_histories,
        group_field="sector",
        all_groups=all_sectors,
    )
    ind_res = simulate_backtest(
        evals_by_date=evals_by_date,
        rebalance_dates=rebalance_dates,
        price_histories=price_histories,
        group_field="industry_group",
        all_groups=all_industry_groups,
    )

    for d in rebalance_dates:
        evs = evals_by_date[d]
        states = Counter(ev.debt_state for ev in evs)
        zero_sectors = len({ev.sector for ev in evs if ev.debt_state == "zero" and not ev.financial})
        print(
            f"no_debt diag {d.isoformat()}: evals={len(evs)} states={dict(states)} "
            f"sectors_with_zero_debt={zero_sectors}/{len(all_sectors)}",
            file=sys.stderr,
        )

    no_debt: dict[str, Any] = {}
    no_debt_specs: tuple[tuple[Literal["sector", "industry_group"], list[str]], ...] = (
        ("sector", all_sectors),
        ("industry_group", all_industry_groups),
    )
    for field, groups in no_debt_specs:
        try:
            no_debt[field] = simulate_backtest(
                evals_by_date=evals_by_date,
                rebalance_dates=rebalance_dates,
                price_histories=price_histories,
                group_field=field,
                all_groups=groups,
                no_debt_only=True,
            )
        except RuntimeError as exc:
            print(f"no_debt {field}: omitted ({exc})", file=sys.stderr)

    for run_name, run_res in (("sector", sector_res), ("industry_group", ind_res)):
        if run_res["hold_years"] < MIN_HOLD_YEARS:
            raise RuntimeError(
                f"Hold-years gate failed for {run_name}: {run_res['hold_years']} < {MIN_HOLD_YEARS} "
                f"(first counted rebalance {run_res['first_rebalance_date']})"
            )

    result: dict[str, Any] = {
        "schema_version": 1,
        "generated_at": datetime.now(UTC).replace(microsecond=0).isoformat(),
        "universe": "sp500",
        "universe_count": len(tickers),
        **sector_res,
        "industry_group": ind_res,
        **({"no_debt": no_debt} if no_debt else {}),
        "caveats": _build_caveats(sector_res["excluded_years"], ind_res["excluded_years"]),
    }

    dest = output_path or (_SMOKE_OUTPUT_PATH if limit is not None else _DEFAULT_OUTPUT_PATH)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".tmp")
    tmp.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    tmp.replace(dest)

    print(f"First rebalance date: {result['first_rebalance_date']}")
    print(f"Hold years: {result['hold_years']}")
    print(
        f"Sector CAGRs — Portfolio: {result['portfolio_cagr']:.2%}, "
        f"SPY: {result['spy_cagr']:.2%}, "
        f"Baseline: {result['baseline_cagr']:.2%}"
    )
    print(
        f"Industry Group CAGRs — Portfolio: {ind_res['portfolio_cagr']:.2%}, "
        f"SPY: {ind_res['spy_cagr']:.2%}, "
        f"Baseline: {ind_res['baseline_cagr']:.2%}"
    )
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.backtest")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("probe", help="Probe Yahoo chart history for SPY and 20 S&P 500 tickers")
    parser.add_argument("--limit", type=int, default=None, help="Limit universe size for smoke runs")
    parser.add_argument("--output", type=Path, default=None, help="Output JSON path")
    args = parser.parse_args(argv)
    if args.command == "probe":
        return run_probe()
    run_backtest(limit=args.limit, output_path=args.output)
    return 0


if __name__ == "__main__":
    sys.exit(main())
