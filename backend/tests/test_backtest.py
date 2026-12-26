"""Tests for point-in-time backtest logic (no network)."""

from __future__ import annotations

import json
import math
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from app import backtest, sp1500_map

_NY_TZ = ZoneInfo("America/New_York")
_RESULTS_PATH = Path(__file__).resolve().parents[1] / "data" / "backtest-oe-yield.json"
_FRONTEND_RESULTS_PATH = (
    Path(__file__).resolve().parents[2] / "frontend" / "public" / "backtest" / "backtest-oe-yield.json"
)


def _make_annual_fact(fy: int, val: float, filed: str) -> dict[str, Any]:
    return {
        "start": f"{fy}-01-01",
        "end": f"{fy}-12-31",
        "val": val,
        "fy": fy,
        "fp": "FY",
        "form": "10-K",
        "filed": filed,
    }


def _make_instant_fact(fy: int, val: float, filed: str) -> dict[str, Any]:
    return {
        "end": f"{fy}-12-31",
        "val": val,
        "fy": fy,
        "fp": "FY",
        "form": "10-K",
        "filed": filed,
    }


def _make_companyfacts(
    *,
    years: list[int],
    ocf_by_year: dict[int, list[tuple[float, str]]],
    capex_by_year: dict[int, list[tuple[float, str]]],
    da_by_year: dict[int, list[tuple[float, str]]],
    shares_by_year: dict[int, list[tuple[float, str]]],
    rev_by_year: dict[int, list[tuple[float, str]]] | None = None,
) -> dict[str, Any]:
    def _build_series(by_year: dict[int, list[tuple[float, str]]], *, instant: bool = False) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for fy in years:
            for val, filed in by_year.get(fy, []):
                out.append(
                    _make_instant_fact(fy, val, filed)
                    if instant
                    else _make_annual_fact(fy, val, filed)
                )
        return out

    rev_map = rev_by_year or {y: [(1000.0, ocf_by_year[y][0][1])] for y in years}
    return {
        "cik": 12345,
        "entityName": "Fixture Corp",
        "facts": {
            "us-gaap": {
                "Revenues": {"units": {"USD": _build_series(rev_map)}},
                "NetIncomeLoss": {
                    "units": {
                        "USD": _build_series(
                            {y: [(100.0, ocf_by_year[y][0][1])] for y in years}
                        )
                    }
                },
                "NetCashProvidedByUsedInOperatingActivities": {
                    "units": {"USD": _build_series(ocf_by_year)}
                },
                "PaymentsToAcquirePropertyPlantAndEquipment": {
                    "units": {"USD": _build_series(capex_by_year)}
                },
                "DepreciationDepletionAndAmortization": {
                    "units": {"USD": _build_series(da_by_year)}
                },
                "WeightedAverageNumberOfDilutedSharesOutstanding": {
                    "units": {"shares": _build_series(shares_by_year)}
                },
            }
        },
    }


def _make_yahoo_payload(
    bars: list[tuple[date, float, float]],
    splits: list[tuple[date, float, float]] | None = None,
) -> dict[str, Any]:
    timestamps = [
        int(datetime(d.year, d.month, d.day, 14, 30, tzinfo=_NY_TZ).timestamp())
        for d, _, _ in bars
    ]
    closes = [c for _, c, _ in bars]
    adjcloses = [a for _, _, a in bars]
    split_events: dict[str, Any] = {}
    for idx, (ex_d, num, den) in enumerate(splits or []):
        ts = int(datetime(ex_d.year, ex_d.month, ex_d.day, 14, 30, tzinfo=_NY_TZ).timestamp())
        split_events[str(idx)] = {"date": ts, "numerator": num, "denominator": den}
    return {
        "chart": {
            "result": [
                {
                    "meta": {"dataGranularity": "1d"},
                    "timestamp": timestamps,
                    "indicators": {
                        "quote": [{"close": closes}],
                        "adjclose": [{"adjclose": adjcloses}],
                    },
                    "events": {"splits": split_events},
                }
            ]
        }
    }


def test_lookahead_fact_ignored_on_rebalance_date() -> None:
    """Proof 3: a fact filed after D must not change rank on D."""
    d_rebalance = date(2020, 4, 1)
    years = [2017, 2018, 2019]

    cf_a = _make_companyfacts(
        years=years,
        ocf_by_year={
            2017: [(200.0, "2018-03-01")],
            2018: [(200.0, "2019-03-01")],
            2019: [(200.0, "2020-03-01"), (900.0, "2020-05-15")],
        },
        capex_by_year={y: [(50.0, f"{y + 1}-03-01")] for y in years},
        da_by_year={y: [(60.0, f"{y + 1}-03-01")] for y in years},
        shares_by_year={y: [(100.0, f"{y + 1}-03-01")] for y in years},
    )
    cf_b = _make_companyfacts(
        years=years,
        ocf_by_year={
            2017: [(300.0, "2018-03-01")],
            2018: [(300.0, "2019-03-01")],
            2019: [(300.0, "2020-03-01")],
        },
        capex_by_year={y: [(50.0, f"{y + 1}-03-01")] for y in years},
        da_by_year={y: [(60.0, f"{y + 1}-03-01")] for y in years},
        shares_by_year={y: [(100.0, f"{y + 1}-03-01")] for y in years},
    )
    hist_a = backtest.parse_yahoo_chart("AAA", _make_yahoo_payload([(d_rebalance, 50.0, 50.0)]))
    hist_b = backtest.parse_yahoo_chart("BBB", _make_yahoo_payload([(d_rebalance, 50.0, 50.0)]))

    ev_a = backtest.evaluate_ticker_at_date(
        "AAA",
        cf_a,
        hist_a,
        d_rebalance,
        sector="Industrials",
        industry_group="Capital Goods",
        financial=False,
    )
    ev_b = backtest.evaluate_ticker_at_date(
        "BBB",
        cf_b,
        hist_b,
        d_rebalance,
        sector="Industrials",
        industry_group="Capital Goods",
        financial=False,
    )
    assert ev_a is not None
    assert ev_b is not None
    assert math.isclose(ev_a.oe_yield_cons, 0.03, rel_tol=1e-9)
    assert math.isclose(ev_b.oe_yield_cons, 0.05, rel_tol=1e-9)

    picks, skipped, _weights = backtest.select_group_picks(
        [ev_a, ev_b],
        group_field="sector",
        all_groups=["Industrials"],
    )
    assert skipped == []
    assert picks["Industrials"].ticker == "BBB"


def test_post_date_split_does_not_change_yield() -> None:
    """Proof 5: a split dated after D gives the exact same yield on D as without the split."""
    d_rebalance = date(2020, 4, 1)
    years = [2017, 2018, 2019]
    cf = _make_companyfacts(
        years=years,
        ocf_by_year={y: [(250.0, f"{y + 1}-03-01")] for y in years},
        capex_by_year={y: [(50.0, f"{y + 1}-03-01")] for y in years},
        da_by_year={y: [(60.0, f"{y + 1}-03-01")] for y in years},
        shares_by_year={y: [(100.0, f"{y + 1}-03-01")] for y in years},
    )
    hist_no_split = backtest.parse_yahoo_chart(
        "SPLT", _make_yahoo_payload([(d_rebalance, 80.0, 80.0)])
    )
    hist_post_split = backtest.parse_yahoo_chart(
        "SPLT",
        _make_yahoo_payload(
            [(d_rebalance, 20.0, 20.0)],
            splits=[(date(2020, 8, 31), 4.0, 1.0)],
        ),
    )

    ev_plain = backtest.evaluate_ticker_at_date(
        "SPLT",
        cf,
        hist_no_split,
        d_rebalance,
        sector="Information Technology",
        industry_group="Software & Services",
        financial=False,
    )
    ev_split = backtest.evaluate_ticker_at_date(
        "SPLT",
        cf,
        hist_post_split,
        d_rebalance,
        sector="Information Technology",
        industry_group="Software & Services",
        financial=False,
    )
    assert ev_plain is not None
    assert ev_split is not None
    assert math.isclose(ev_plain.oe_yield_cons, ev_split.oe_yield_cons, rel_tol=1e-9)
    assert math.isclose(ev_split.price_on_d, 80.0, rel_tol=1e-9)


def test_metrics_match_handmade_three_year_series() -> None:
    """Proof 6: 3-year hand-made return series matches CAGR, max drawdown, and hit rate."""
    d0 = date(2020, 4, 1)
    d0_mid = date(2020, 9, 1)
    d1 = date(2021, 4, 1)
    d1_mid = date(2021, 9, 1)
    d2 = date(2022, 4, 1)
    d2_mid = date(2022, 9, 1)
    d3 = date(2023, 4, 1)

    spy_bars = [
        (d0, 100.0, 100.0),
        (d0_mid, 105.0, 105.0),
        (d1, 110.0, 110.0),
        (d1_mid, 100.0, 100.0),
        (d2, 121.0, 121.0),
        (d2_mid, 115.0, 115.0),
        (d3, 121.0, 121.0),
    ]
    pick_bars = [
        (d0, 100.0, 100.0),
        (d0_mid, 130.0, 130.0),
        (d1, 120.0, 120.0),
        (d1_mid, 90.0, 90.0),
        (d2, 108.0, 108.0),
        (d2_mid, 120.0, 120.0),
        (d3, 129.6, 129.6),
    ]
    histories = {
        "SPY": backtest.parse_yahoo_chart("SPY", _make_yahoo_payload(spy_bars)),
        "AAA": backtest.parse_yahoo_chart("AAA", _make_yahoo_payload(pick_bars)),
    }
    eval_item = backtest.TickerEval(
        ticker="AAA",
        sector="Energy",
        industry_group="Energy",
        oe_yield_cons=0.08,
        price_on_d=100.0,
        filing_dates_used=["2020-03-01"],
    )
    res = backtest.simulate_backtest(
        evals_by_date={d0: [eval_item], d1: [eval_item], d2: [eval_item]},
        rebalance_dates=[d0, d1, d2, d3],
        price_histories=histories,
        group_field="sector",
        all_groups=["Energy"],
    )

    expected_port_cagr = 1.296 ** (1.0 / 3.0) - 1.0
    expected_spy_cagr = 1.21 ** (1.0 / 3.0) - 1.0
    expected_max_dd = (90.0 / 130.0) - 1.0
    expected_hit_rate = 2.0 / 3.0

    assert math.isclose(res["portfolio_cagr"], expected_port_cagr, abs_tol=1e-6)
    assert math.isclose(res["spy_cagr"], expected_spy_cagr, abs_tol=1e-6)
    assert math.isclose(res["excess_cagr"], expected_port_cagr - expected_spy_cagr, abs_tol=1e-5)
    assert math.isclose(res["max_drawdown"]["portfolio"], expected_max_dd, abs_tol=1e-6)
    assert math.isclose(res["hit_rate"], expected_hit_rate, abs_tol=1e-6)


def test_empty_group_is_skipped_and_weights_sum_to_one() -> None:
    """Proof 7: a group with no eligible name is skipped and remaining weights sum to 1."""
    eligible = [
        backtest.TickerEval("AAA", "Energy", "Energy", 0.09, 50.0, ["2020-03-01"]),
        backtest.TickerEval("BBB", "Utilities", "Utilities", 0.06, 40.0, ["2020-03-01"]),
    ]
    picks, skipped, weights = backtest.select_group_picks(
        eligible,
        group_field="sector",
        all_groups=["Energy", "Health Care", "Utilities"],
    )
    assert skipped == ["Health Care"]
    assert set(picks) == {"Energy", "Utilities"}
    assert math.isclose(sum(weights.values()), 1.0, rel_tol=1e-12)
    assert math.isclose(weights["AAA"], 0.5, rel_tol=1e-12)
    assert math.isclose(weights["BBB"], 0.5, rel_tol=1e-12)


def test_missing_end_of_hold_price_raises() -> None:
    d0 = date(2020, 4, 1)
    d1 = date(2021, 4, 1)
    histories = {
        "SPY": backtest.parse_yahoo_chart("SPY", _make_yahoo_payload([(d0, 100.0, 100.0), (d1, 110.0, 110.0)])),
        "AAA": backtest.parse_yahoo_chart("AAA", _make_yahoo_payload([(d0, 50.0, 50.0)])),
    }
    ev = backtest.TickerEval("AAA", "Energy", "Energy", 0.08, 50.0, ["2020-03-01"])
    with pytest.raises(RuntimeError, match="Missing end-of-hold price"):
        backtest.simulate_backtest(
            evals_by_date={d0: [ev]},
            rebalance_dates=[d0, d1],
            price_histories=histories,
            group_field="sector",
            all_groups=["Energy"],
        )


def test_all_sp500_sub_industries_mapped_to_industry_group() -> None:
    constituents = sp1500_map.load_constituents()
    unmapped = {
        c.sub_industry
        for c in constituents.values()
        if c.index == "sp500"
        and c.sub_industry is not None
        and c.sub_industry not in backtest.SUB_INDUSTRY_TO_INDUSTRY_GROUP
    }
    assert unmapped == set()


def test_committed_results_file_contract() -> None:
    """Proof 9: verify committed backtest-oe-yield.json schema and >= 10 hold years."""
    if not _RESULTS_PATH.is_file():
        pytest.skip("backend/data/backtest-oe-yield.json not yet generated (round 2)")
    data = json.loads(_RESULTS_PATH.read_text(encoding="utf-8"))
    for key in (
        "portfolio_cagr",
        "spy_cagr",
        "baseline_cagr",
        "excess_cagr",
        "max_drawdown",
        "hit_rate",
        "per_group",
        "picks_log",
        "caveats",
        "hold_years",
        "first_rebalance_date",
        "excluded_years",
        "industry_group",
    ):
        assert key in data, f"Missing key: {key}"
    assert "excluded_years" in data["industry_group"]
    assert data["hold_years"] >= 10
    assert data["picks_log"]
    assert data["caveats"]
    assert "no_debt" in data
    for field in ("sector", "industry_group"):
        assert field in data["no_debt"]
        nd = data["no_debt"][field]
        assert nd["hold_years"] >= 10
        assert nd["yearly"]
        assert all("cash_weight" in row for row in nd["yearly"])
    assert timedelta(days=1).days == 1


def test_coverage_excludes_one_of_eleven_and_counts_six_of_eleven() -> None:
    """1-of-11 year is excluded from all metrics; 6-of-11 year counts with exact hand metrics."""
    d0 = date(2011, 4, 1)
    d0_mid = date(2011, 9, 1)
    d1 = date(2012, 4, 2)
    d1_mid = date(2012, 9, 1)
    d2 = date(2013, 4, 1)

    sectors = [f"Sector_{i}" for i in range(11)]
    spy_bars = [
        (d0, 100.0, 100.0),
        (d0_mid, 50.0, 50.0),
        (d1, 80.0, 80.0),
        (d1_mid, 72.0, 72.0),
        (d2, 88.0, 88.0),
    ]
    histories: dict[str, backtest.PriceHistory] = {
        "SPY": backtest.parse_yahoo_chart("SPY", _make_yahoo_payload(spy_bars)),
    }
    evals_d0: list[backtest.TickerEval] = []
    evals_d1: list[backtest.TickerEval] = []

    for i in range(6):
        ticker = f"T{i}"
        bars = [
            (d0, 100.0, 100.0),
            (d0_mid, 20.0, 20.0),
            (d1, 200.0, 200.0),
            (d1_mid, 180.0, 180.0),
            (d2, 240.0, 240.0),
        ]
        histories[ticker] = backtest.parse_yahoo_chart(ticker, _make_yahoo_payload(bars))
        ev = backtest.TickerEval(
            ticker=ticker,
            sector=sectors[i],
            industry_group=sectors[i],
            oe_yield_cons=0.05 + 0.01 * i,
            price_on_d=100.0,
            filing_dates_used=["2012-03-01"],
        )
        if i == 0:
            evals_d0.append(ev)
        evals_d1.append(ev)

    res = backtest.simulate_backtest(
        evals_by_date={d0: evals_d0, d1: evals_d1},
        rebalance_dates=[d0, d1, d2],
        price_histories=histories,
        group_field="sector",
        all_groups=sectors,
    )

    assert res["hold_years"] == 1
    assert res["first_rebalance_date"] == d1.isoformat()
    assert res["last_rebalance_date"] == d2.isoformat()
    assert len(res["excluded_years"]) == 1
    excl = res["excluded_years"][0]
    assert excl["year"] == 2011
    assert excl["eligible_groups"] == 1
    assert excl["total_groups"] == 11
    assert "1/11" in excl["reason"]

    assert [r["year"] for r in res["yearly"]] == [2012]
    assert math.isclose(res["portfolio_cagr"], 0.20, abs_tol=1e-6)
    assert math.isclose(res["baseline_cagr"], 0.20, abs_tol=1e-6)
    assert math.isclose(res["spy_cagr"], 0.10, abs_tol=1e-6)
    assert math.isclose(res["excess_cagr"], 0.10, abs_tol=1e-6)
    assert math.isclose(res["max_drawdown"]["portfolio"], -0.10, abs_tol=1e-6)
    assert math.isclose(res["max_drawdown"]["baseline"], -0.10, abs_tol=1e-6)
    assert math.isclose(res["max_drawdown"]["spy"], -0.10, abs_tol=1e-6)
    assert math.isclose(res["hit_rate"], 1.0, abs_tol=1e-6)


def test_industry_group_coverage_ratio_boundary() -> None:
    """Industry group run uses the shared 6/11 ratio: 13/25 excluded, 14/25 counted."""
    assert not backtest.meets_group_coverage(13, 25)
    assert backtest.meets_group_coverage(14, 25)
    assert not backtest.meets_group_coverage(5, 11)
    assert backtest.meets_group_coverage(6, 11)

    d0 = date(2011, 4, 1)
    d1 = date(2012, 4, 2)
    d2 = date(2013, 4, 1)
    groups = [f"Group_{i}" for i in range(25)]
    histories: dict[str, backtest.PriceHistory] = {
        "SPY": backtest.parse_yahoo_chart(
            "SPY",
            _make_yahoo_payload([(d0, 100.0, 100.0), (d1, 105.0, 105.0), (d2, 115.5, 115.5)]),
        ),
    }
    evals_d0: list[backtest.TickerEval] = []
    evals_d1: list[backtest.TickerEval] = []
    for i in range(14):
        ticker = f"G{i}"
        histories[ticker] = backtest.parse_yahoo_chart(
            ticker,
            _make_yahoo_payload([(d0, 50.0, 50.0), (d1, 100.0, 100.0), (d2, 120.0, 120.0)]),
        )
        ev = backtest.TickerEval(
            ticker=ticker,
            sector="Industrials",
            industry_group=groups[i],
            oe_yield_cons=0.08,
            price_on_d=100.0,
            filing_dates_used=["2012-03-01"],
        )
        if i < 13:
            evals_d0.append(ev)
        evals_d1.append(ev)

    res = backtest.simulate_backtest(
        evals_by_date={d0: evals_d0, d1: evals_d1},
        rebalance_dates=[d0, d1, d2],
        price_histories=histories,
        group_field="industry_group",
        all_groups=groups,
    )
    assert res["hold_years"] == 1
    assert res["first_rebalance_date"] == d1.isoformat()
    assert len(res["excluded_years"]) == 1
    assert res["excluded_years"][0]["eligible_groups"] == 13
    assert res["excluded_years"][0]["total_groups"] == 25
    assert res["yearly"][0]["picks_count"] == 14


def test_coverage_caveats_record_excluded_years() -> None:
    caveats = backtest._build_caveats(
        [{"year": 2011, "eligible_groups": 1, "total_groups": 11}],
        [{"year": 2011, "eligible_groups": 1, "total_groups": 25}],
    )
    joined = "\n".join(caveats)
    assert "2011 (1/11 groups)" in joined
    assert "2011 (1/25 groups)" in joined


def test_backtest_snapshot_matches_frontend_copy() -> None:
    """Fail CI when the frontend backtest snapshot differs from the backend copy."""
    msg = "run: cp backend/data/backtest-oe-yield.json frontend/public/backtest/"
    assert _RESULTS_PATH.is_file(), f"missing backend snapshot: {_RESULTS_PATH}"
    assert _FRONTEND_RESULTS_PATH.is_file(), msg
    assert _RESULTS_PATH.read_bytes() == _FRONTEND_RESULTS_PATH.read_bytes(), msg


def test_daily_basket_nav_holds_unfilled_weight_in_cash() -> None:
    """A basket with weights summing to 1/2 earns half the stock return; the rest is cash."""
    d0, d1 = date(2020, 4, 1), date(2021, 4, 1)
    hist = backtest.PriceHistory(
        ticker="AAA",
        dates=[d0, d1],
        closes={d0: 100.0, d1: 120.0},
        adjcloses={d0: 100.0, d1: 120.0},
        splits=[],
    )
    nav, ret = backtest._daily_basket_nav({"AAA": 0.5}, {"AAA": hist}, [d1], d0, d1, 1.0)
    assert math.isclose(ret, 0.1, rel_tol=1e-12)
    assert math.isclose(nav[-1], 1.1, rel_tol=1e-12)


def test_no_debt_filter_picks_only_zero_debt_and_skips_financials() -> None:
    """With no_debt_only, picks have debt_state zero and financials never compete."""
    def ev(t: str, grp: str, y: float, debt: str, fin: bool = False) -> backtest.TickerEval:
        return backtest.TickerEval(t, grp, grp, y, 10.0, [], debt_state=debt, financial=fin)

    eligible = [
        ev("HIGH", "Energy", 0.12, "positive"),
        ev("ZERO", "Energy", 0.05, "zero"),
        ev("BANK", "Financials", 0.20, "zero", fin=True),
        ev("LEV", "Utilities", 0.09, "positive"),
    ]
    picks, skipped, weights = backtest.select_group_picks(
        eligible,
        group_field="sector",
        all_groups=["Energy", "Financials", "Utilities"],
        no_debt_only=True,
    )
    assert {g: p.ticker for g, p in picks.items()} == {"Energy": "ZERO"}
    assert skipped == ["Financials", "Utilities"]
    assert weights == {"ZERO": 1.0 / 3}
