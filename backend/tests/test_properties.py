"""Property-based tests for owner earnings, metrics, payback, and EDGAR normalization."""

from __future__ import annotations

import copy
import math
import re
from datetime import date, timedelta
from typing import Any, cast

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from app import sources
from app.edgar import (
    MATERIAL_INTEREST_PCT_OF_REVENUE,
    _compose_capex,
    _owner_earnings,
    _resolve_ocf,
    apply_market_splits,
    compose_debt,
    fiscal_year_label,
    latest_filed,
    map_companyfacts_to_statements,
)
from app.metrics import (
    CLOSE_YIELD_LABELS,
    LOCKED_GROUPS,
    LOCKED_LABELS,
    PERCENT_LABELS,
    PRICE_MULTIPLE_LABELS,
    TREASURY_LABEL,
    StatementRow,
    build_table,
    compute_year,
    format_cell,
)
from app.payback import (
    average_oe,
    build_payback,
    conservative_pair,
    payback_years,
    treasury_payback_years,
)
from app.quote import Split

DOLLAR_FIELDS = (
    "revenue",
    "net_income",
    "equity",
    "assets",
    "total_liabilities",
    "debt",
    "owner_earnings",
    "dividends",
    "cash",
)

PER_SHARE_LABELS = tuple(
    next(group["labels"] for group in LOCKED_GROUPS if group["id"] == "per_share")
)

_FINITE_AMOUNT = st.floats(
    min_value=-1e9,
    max_value=1e9,
    allow_nan=False,
    allow_infinity=False,
)
_NONZERO_MAGNITUDE = st.floats(
    min_value=1e-2,
    max_value=1e9,
    allow_nan=False,
    allow_infinity=False,
)
_SIGNED_NONZERO_OR_NONE = st.one_of(
    st.none(),
    st.just(0.0),
    _NONZERO_MAGNITUDE,
    _NONZERO_MAGNITUDE.map(lambda x: -x),
)
_POSITIVE_SHARES = st.floats(
    min_value=1.0,
    max_value=1e12,
    allow_nan=False,
    allow_infinity=False,
)
_POSITIVE_PRICE = st.floats(
    min_value=0.01,
    max_value=1e6,
    allow_nan=False,
    allow_infinity=False,
)
_POSITIVE_RATE = st.floats(
    min_value=1e-4,
    max_value=1.0,
    allow_nan=False,
    allow_infinity=False,
)
_POSITIVE_SCALE = st.floats(
    min_value=1e-3,
    max_value=1e3,
    allow_nan=False,
    allow_infinity=False,
)
_SPLIT_RATIO = st.floats(
    min_value=0.05,
    max_value=50.0,
    allow_nan=False,
    allow_infinity=False,
)
_YEAR = st.integers(min_value=2010, max_value=2030)
_YEAR_DICT = st.dictionaries(_YEAR, _FINITE_AMOUNT, max_size=8)


def _assert_close_or_both_none(
    actual: float | None,
    expected: float | None,
    *,
    rel_tol: float = 1e-9,
    abs_tol: float = 1e-9,
) -> None:
    if expected is None:
        assert actual is None
        return
    assert actual is not None
    assert math.isclose(actual, expected, rel_tol=rel_tol, abs_tol=abs_tol)


@settings(deadline=None, max_examples=100)
@given(ocf=_YEAR_DICT, capex=_YEAR_DICT, da=_YEAR_DICT)
def test_owner_earnings_leg_selection_and_bounds(
    ocf: dict[int, float],
    capex: dict[int, float],
    da: dict[int, float],
) -> None:
    result = _owner_earnings(ocf, capex, da)
    assert set(result) <= set(ocf)
    for year, ocf_val in ocf.items():
        has_capex = year in capex
        has_da = year in da
        if has_capex and has_da:
            assert result[year] == ocf_val - min(capex[year], da[year])
            assert result[year] >= ocf_val - max(capex[year], da[year])
        elif has_capex:
            assert result[year] == ocf_val - capex[year]
        elif has_da:
            assert result[year] == ocf_val - da[year]
        else:
            assert year not in result


@settings(deadline=None, max_examples=100)
@given(ocf=_YEAR_DICT, capex=_YEAR_DICT, da=_YEAR_DICT, delta=_FINITE_AMOUNT)
def test_owner_earnings_shift_linearity(
    ocf: dict[int, float],
    capex: dict[int, float],
    da: dict[int, float],
    delta: float,
) -> None:
    baseline = _owner_earnings(ocf, capex, da)
    shifted = _owner_earnings({y: v + delta for y, v in ocf.items()}, capex, da)
    assert set(shifted) == set(baseline)
    for year, base_oe in baseline.items():
        maint = min(capex[year], da[year]) if (year in capex and year in da) else capex.get(year, da.get(year, 0.0))
        scale = max(1.0, abs(ocf[year]), abs(delta), abs(maint))
        assert math.isclose(
            shifted[year],
            base_oe + delta,
            rel_tol=1e-9,
            abs_tol=1e-9 * scale,
        )


def _as_row(raw: dict[str, float | None]) -> StatementRow:
    """Generated rows pick fields by name, so the key set is only known at runtime."""
    return cast(StatementRow, raw)


@st.composite
def _statement_dict(draw: st.DrawFn, *, allow_dps_override: bool = False) -> dict[str, float | None]:
    stmt: dict[str, float | None] = {
        field: draw(_SIGNED_NONZERO_OR_NONE) for field in DOLLAR_FIELDS
    }
    stmt["shares"] = draw(st.one_of(st.none(), st.just(0.0), _POSITIVE_SHARES))
    if allow_dps_override:
        stmt["dividends_per_share"] = draw(st.one_of(st.none(), _POSITIVE_PRICE))
    return stmt


@settings(deadline=None, max_examples=100)
@given(
    years=st.lists(_YEAR, min_size=0, max_size=6, unique=True),
    data=st.data(),
    treasury_yield=st.one_of(st.none(), st.just(0.0), _POSITIVE_RATE),
    previous_close=st.one_of(st.none(), st.just(0.0), _POSITIVE_PRICE),
)
def test_compute_year_and_build_table_contract(
    years: list[int],
    data: st.DataObject,
    treasury_yield: float | None,
    previous_close: float | None,
) -> None:
    statements: dict[int, StatementRow] = {
        year: _as_row(data.draw(_statement_dict(allow_dps_override=True))) for year in years
    }
    single = compute_year(
        statements[years[0]] if years else {},
        treasury_yield,
        previous_close,
    )
    assert set(single) == set(LOCKED_LABELS)

    treasury_by_year = (
        {year: treasury_yield for year in years}
        if treasury_yield is not None
        else None
    )
    table = build_table(years, statements, treasury_by_year, previous_close)
    assert len(table) == len(LOCKED_LABELS)
    assert [row["metric"] for row in table] == LOCKED_LABELS


@settings(deadline=None, max_examples=100)
@given(
    stmt=_statement_dict(allow_dps_override=False),
    scale=_POSITIVE_SCALE,
    treasury_yield=st.one_of(st.none(), _POSITIVE_RATE),
    previous_close=st.one_of(st.none(), _POSITIVE_PRICE),
)
def test_metrics_scale_invariance(
    stmt: dict[str, float | None],
    scale: float,
    treasury_yield: float | None,
    previous_close: float | None,
) -> None:
    scaled_stmt = dict(stmt)
    for field in DOLLAR_FIELDS:
        val = stmt[field]
        if val is not None:
            scaled_stmt[field] = val * scale

    before = compute_year(_as_row(stmt), treasury_yield, previous_close)
    after = compute_year(_as_row(scaled_stmt), treasury_yield, previous_close)

    for label in PERCENT_LABELS:
        _assert_close_or_both_none(after[label], before[label])

    for label in PER_SHARE_LABELS:
        before_val = before[label]
        expected = None if before_val is None else before_val * scale
        _assert_close_or_both_none(after[label], expected)

    before_treasury = before[TREASURY_LABEL]
    expected_treasury = None if before_treasury is None else before_treasury * scale
    _assert_close_or_both_none(after[TREASURY_LABEL], expected_treasury)


@settings(deadline=None, max_examples=100)
@given(
    stmt=_statement_dict(allow_dps_override=True),
    factor=_POSITIVE_SCALE,
    treasury_yield=st.one_of(st.none(), _POSITIVE_RATE),
    previous_close=_POSITIVE_PRICE,
)
def test_metrics_split_invariance(
    stmt: dict[str, float | None],
    factor: float,
    treasury_yield: float | None,
    previous_close: float,
) -> None:
    split_stmt = dict(stmt)
    if split_stmt["shares"] is not None:
        split_stmt["shares"] = split_stmt["shares"] * factor
    dps = split_stmt.get("dividends_per_share")
    if dps is not None:
        split_stmt["dividends_per_share"] = dps / factor

    before = compute_year(_as_row(stmt), treasury_yield, previous_close)
    after = compute_year(_as_row(split_stmt), treasury_yield, previous_close / factor)

    for label in CLOSE_YIELD_LABELS:
        _assert_close_or_both_none(after[label], before[label])

    for label in PER_SHARE_LABELS:
        before_val = before[label]
        expected = None if before_val is None else before_val / factor
        _assert_close_or_both_none(after[label], expected)


@settings(deadline=None, max_examples=100)
@given(
    label=st.sampled_from(LOCKED_LABELS),
    zero_or_none=st.sampled_from([0.0, None]),
    numerator=_FINITE_AMOUNT,
)
def test_zero_or_none_denominators_never_raise_and_format_dash(
    label: str,
    zero_or_none: float | None,
    numerator: float,
) -> None:
    stmt: dict[str, float | None] = {
        field: numerator for field in DOLLAR_FIELDS
    }
    stmt.update(
        {
            "revenue": zero_or_none,
            "equity": zero_or_none,
            "assets": zero_or_none,
            "total_liabilities": zero_or_none,
            "debt": zero_or_none,
            "net_income": zero_or_none,
            "owner_earnings": zero_or_none,
            "shares": zero_or_none,
        }
    )
    computed = compute_year(_as_row(stmt), treasury_yield=zero_or_none, previous_close=zero_or_none)
    non_ratio_fields = {"Shares Outstanding", "30 Year Treasury (DGS30)"}
    for metric_label, val in computed.items():
        if metric_label in non_ratio_fields:
            assert val == zero_or_none
        else:
            assert val is None
    assert format_cell(label, None) == "—"


@settings(deadline=None, max_examples=100)
@given(
    stockholders_equity=_FINITE_AMOUNT,
    goodwill=_SIGNED_NONZERO_OR_NONE,
    intangibles=_SIGNED_NONZERO_OR_NONE,
    preferred=_SIGNED_NONZERO_OR_NONE,
    shares=_POSITIVE_SHARES,
    previous_close=_POSITIVE_PRICE,
)
def test_ntav_formula_missing_components_and_negative_sign(
    stockholders_equity: float,
    goodwill: float | None,
    intangibles: float | None,
    preferred: float | None,
    shares: float,
    previous_close: float,
) -> None:
    stmt: StatementRow = {
        "stockholders_equity": stockholders_equity,
        "goodwill": goodwill,
        "intangibles_ex_goodwill": intangibles,
        "preferred_stock": preferred,
        "shares": shares,
    }
    year = compute_year(stmt, 0.05, previous_close=previous_close)
    expected_tangible = (
        ((stockholders_equity - (goodwill or 0.0)) - (intangibles or 0.0)) - (preferred or 0.0)
    )
    expected_ntav_ps = expected_tangible / shares
    actual_ntav_ps = year["Net Tangible Asset Value per Share"]
    scale = (
        max(
            1.0,
            abs(stockholders_equity),
            abs(goodwill or 0.0),
            abs(intangibles or 0.0),
            abs(preferred or 0.0),
        )
        / shares
    )
    assert actual_ntav_ps is not None
    assert math.isclose(actual_ntav_ps, expected_ntav_ps, rel_tol=1e-9, abs_tol=1e-9 * scale)
    _assert_close_or_both_none(
        year["Net Tangible Asset Value per Share / Last Close Price"],
        expected_ntav_ps / previous_close,
        rel_tol=1e-9,
        abs_tol=1e-9 * max(1.0, scale / previous_close),
    )

    zero_filled_stmt: StatementRow = {
        "stockholders_equity": stockholders_equity,
        "goodwill": 0.0 if goodwill is None else goodwill,
        "intangibles_ex_goodwill": 0.0 if intangibles is None else intangibles,
        "preferred_stock": 0.0 if preferred is None else preferred,
        "shares": shares,
    }
    assert (
        compute_year(zero_filled_stmt, 0.05, previous_close=previous_close)[
            "Net Tangible Asset Value per Share"
        ]
        == actual_ntav_ps
    )

    table = build_table([2024], {2024: stmt}, {2024: 0.05}, previous_close=previous_close)
    ntav_row = next(r for r in table if r["metric"] == "Net Tangible Asset Value per Share")
    if expected_ntav_ps < 0:
        assert actual_ntav_ps < 0
        assert ntav_row["values"]["2024"].startswith("-$")
    else:
        assert actual_ntav_ps >= 0
        assert ntav_row["values"]["2024"].startswith("$")


@settings(deadline=None, max_examples=100)
@given(
    stockholders_equity=_FINITE_AMOUNT,
    goodwill=_SIGNED_NONZERO_OR_NONE,
    intangibles=_SIGNED_NONZERO_OR_NONE,
    preferred=_SIGNED_NONZERO_OR_NONE,
    shares=_POSITIVE_SHARES,
    previous_close=_POSITIVE_PRICE,
    mode=st.sampled_from(
        [
            "null_equity",
            "omitted_equity",
            "omitted_goodwill",
            "omitted_intangibles",
            "omitted_preferred",
        ]
    ),
)
def test_ntav_missing_or_null_equity_or_omitted_key_returns_none(
    stockholders_equity: float,
    goodwill: float | None,
    intangibles: float | None,
    preferred: float | None,
    shares: float,
    previous_close: float,
    mode: str,
) -> None:
    stmt: dict[str, float | None] = {
        "stockholders_equity": None if mode == "null_equity" else stockholders_equity,
        "goodwill": goodwill,
        "intangibles_ex_goodwill": intangibles,
        "preferred_stock": preferred,
        "shares": shares,
    }
    omitted_key_by_mode = {
        "omitted_equity": "stockholders_equity",
        "omitted_goodwill": "goodwill",
        "omitted_intangibles": "intangibles_ex_goodwill",
        "omitted_preferred": "preferred_stock",
    }
    if mode in omitted_key_by_mode:
        stmt.pop(omitted_key_by_mode[mode])

    row = _as_row(stmt)
    year = compute_year(row, 0.05, previous_close=previous_close)
    assert year["Net Tangible Asset Value per Share"] is None
    assert year["Net Tangible Asset Value per Share / Last Close Price"] is None

    table = build_table([2024], {2024: row}, {2024: 0.05}, previous_close=previous_close)
    for label in (
        "Net Tangible Asset Value per Share",
        "Net Tangible Asset Value per Share / Last Close Price",
    ):
        metric_row = next(r for r in table if r["metric"] == label)
        assert metric_row["raw"]["2024"] is None
        assert metric_row["values"]["2024"] == "—"


@settings(deadline=None, max_examples=100)
@given(
    stmt=_statement_dict(allow_dps_override=True),
    year=_YEAR,
    treasury_yield=st.one_of(st.none(), _POSITIVE_RATE),
    previous_close=_POSITIVE_PRICE,
)
def test_missing_close_or_owner_earnings_blanks_close_yield_rows(
    stmt: dict[str, float | None],
    year: int,
    treasury_yield: float | None,
    previous_close: float,
) -> None:
    treasury_by_year = {year: treasury_yield} if treasury_yield is not None else None
    year_key = str(year)

    no_close_computed = compute_year(_as_row(stmt), treasury_yield, previous_close=None)
    no_close_table = build_table([year], {year: _as_row(stmt)}, treasury_by_year, previous_close=None)
    for label in CLOSE_YIELD_LABELS | PRICE_MULTIPLE_LABELS:
        assert no_close_computed[label] is None
        row = next(r for r in no_close_table if r["metric"] == label)
        assert row["raw"][year_key] is None
        assert row["values"][year_key] == "—"

    no_oe_stmt = dict(stmt)
    no_oe_stmt["owner_earnings"] = None
    no_oe_computed = compute_year(
        _as_row(no_oe_stmt), treasury_yield, previous_close=previous_close
    )
    no_oe_table = build_table(
        [year], {year: _as_row(no_oe_stmt)}, treasury_by_year, previous_close=previous_close
    )
    for label in (
        "Owner Earnings / Last Close Price",
        "Last Close Price / Owner Earnings per Share",
        "Owner Earnings per Share",
        TREASURY_LABEL,
    ):
        assert no_oe_computed[label] is None
        row = next(r for r in no_oe_table if r["metric"] == label)
        assert row["raw"][year_key] is None
        assert row["values"][year_key] == "—"


@settings(deadline=None, max_examples=100)
@given(
    label=st.sampled_from(LOCKED_LABELS),
    value=st.one_of(
        st.none(),
        st.just(0.0),
        _NONZERO_MAGNITUDE,
        _NONZERO_MAGNITUDE.map(lambda x: -x),
        st.floats(min_value=1e-4, max_value=1e12, allow_nan=False, allow_infinity=False),
        st.floats(min_value=1e-4, max_value=1e12, allow_nan=False, allow_infinity=False).map(
            lambda x: -x
        ),
    ),
)
def test_format_cell_invariants(label: str, value: float | None) -> None:
    cell = format_cell(label, value)
    if value is None:
        assert cell == "—"
        return
    is_neg = value < 0
    assert cell.startswith("-") == is_neg
    if label in CLOSE_YIELD_LABELS or label == "30 Year Treasury (DGS30)":
        assert re.fullmatch(r"-?\d+\.\d{2}%", cell)
    elif label in PRICE_MULTIPLE_LABELS:
        assert re.fullmatch(r"-?\d+\.\d{2}x", cell)
    elif label in PERCENT_LABELS:
        assert re.fullmatch(r"-?\d+\.\d%", cell)
    elif label == "Shares Outstanding":
        if abs(value) >= 1_000_000_000:
            assert re.fullmatch(r"-?\d+\.\d{2}B", cell)
        elif abs(value) >= 1_000_000:
            assert re.fullmatch(r"-?\d+\.\d{2}M", cell)
        else:
            assert re.fullmatch(r"-?\d{1,3}(?:,\d{3})*", cell)
    else:
        assert cell.startswith("-$") if is_neg else cell.startswith("$")
        if abs(value) >= 1_000_000_000:
            assert re.fullmatch(r"-?\$\d+\.\d{2}B", cell)
        elif abs(value) >= 1_000_000:
            assert re.fullmatch(r"-?\$\d+\.\d{2}M", cell)
        else:
            assert re.fullmatch(r"-?\$\d+\.\d{2}", cell)


@settings(deadline=None, max_examples=100)
@given(
    p1=_POSITIVE_PRICE,
    p2=_POSITIVE_PRICE,
    oe1=_POSITIVE_PRICE,
    oe2=_POSITIVE_PRICE,
    non_pos_oe=st.floats(min_value=-1e6, max_value=0.0, allow_nan=False, allow_infinity=False),
)
def test_payback_years_nulls_and_monotonicity(
    p1: float,
    p2: float,
    oe1: float,
    oe2: float,
    non_pos_oe: float,
) -> None:
    assert payback_years(None, oe1) is None
    assert payback_years(p1, None) is None
    assert payback_years(p1, non_pos_oe) is None

    lo_p, hi_p = (p1, p2) if p1 <= p2 else (p2, p1)
    lo_oe, hi_oe = (oe1, oe2) if oe1 <= oe2 else (oe2, oe1)

    res_lo_p = payback_years(lo_p, hi_oe)
    res_hi_p = payback_years(hi_p, hi_oe)
    assert res_lo_p is not None and res_hi_p is not None
    assert res_lo_p == round(lo_p / hi_oe, 1)
    assert res_lo_p <= res_hi_p

    res_lo_oe = payback_years(hi_p, lo_oe)
    res_hi_oe = payback_years(hi_p, hi_oe)
    assert res_lo_oe is not None and res_hi_oe is not None
    assert res_lo_oe >= res_hi_oe


@settings(deadline=None, max_examples=100)
@given(
    r1=_POSITIVE_RATE,
    r2=_POSITIVE_RATE,
    non_pos_r=st.floats(min_value=-1.0, max_value=0.0, allow_nan=False, allow_infinity=False),
)
def test_treasury_payback_years_nulls_and_monotonicity(
    r1: float,
    r2: float,
    non_pos_r: float,
) -> None:
    assert treasury_payback_years(None) is None
    assert treasury_payback_years(non_pos_r) is None
    lo_r, hi_r = (r1, r2) if r1 <= r2 else (r2, r1)
    y_lo = treasury_payback_years(lo_r)
    y_hi = treasury_payback_years(hi_r)
    assert y_lo is not None and y_hi is not None
    assert y_lo == round(1.0 / lo_r, 1)
    assert y_lo >= y_hi


@settings(deadline=None, max_examples=100)
@given(
    values=st.lists(st.one_of(st.none(), _FINITE_AMOUNT), min_size=0, max_size=12),
    tail=st.lists(st.one_of(st.none(), _FINITE_AMOUNT), min_size=0, max_size=5),
    window=st.integers(min_value=1, max_value=8),
)
def test_average_oe_window_and_bounds(
    values: list[float | None],
    tail: list[float | None],
    window: int,
) -> None:
    avg = average_oe(values, window=window)
    assert avg == average_oe(values[:window], window=window)
    padded_window = values[:window] + [None] * max(0, window - len(values))
    assert avg == average_oe(padded_window + tail, window=window)
    present = [v for v in values[:window] if v is not None]
    if not present:
        assert avg is None
    else:
        assert avg is not None
        lo, hi = min(present), max(present)
        assert avg >= lo or math.isclose(avg, lo, rel_tol=1e-12, abs_tol=1e-12)
        assert avg <= hi or math.isclose(avg, hi, rel_tol=1e-12, abs_tol=1e-12)


@settings(deadline=None, max_examples=100)
@given(
    latest=st.one_of(st.none(), _FINITE_AMOUNT),
    avg=st.one_of(st.none(), _FINITE_AMOUNT),
    years=st.one_of(st.none(), st.integers(min_value=0, max_value=10)),
    prefer_longer=st.booleans(),
)
def test_conservative_pair_selection_and_ties(
    latest: float | None,
    avg: float | None,
    years: int | None,
    prefer_longer: bool,
) -> None:
    value, basis = conservative_pair(
        latest,
        avg,
        years=years,
        prefer_longer=prefer_longer,
    )
    expected_avg_label = f"{years}y avg" if isinstance(years, int) and years > 0 else "avg"
    if latest is None and avg is None:
        assert (value, basis) == (None, None)
    elif avg is None:
        assert (value, basis) == (latest, "latest")
    elif latest is None or latest == avg:
        assert (value, basis) == (avg, expected_avg_label)
    else:
        expected_val = max(latest, avg) if prefer_longer else min(latest, avg)
        expected_basis = "latest" if expected_val == latest else expected_avg_label
        assert (value, basis) == (expected_val, expected_basis)


_PAYBACK_TREASURY_RATE = st.one_of(
    st.none(),
    st.just(0.0),
    st.just(-0.0),
    st.floats(min_value=-1.0, max_value=0.0, allow_nan=False, allow_infinity=False),
    _POSITIVE_RATE,
)


def _oe_payback_input(series: list[float | None]) -> tuple[list[str], list[dict[str, Any]]]:
    years = [str(2025 - idx) for idx in range(len(series))]
    raw = dict(zip(years, series, strict=True))
    return years, [{"metric": "Owner Earnings per Share", "values": {}, "raw": raw}]


@st.composite
def _positive_latest_oe_series(draw: st.DrawFn, *, positive_avg: bool) -> list[float | None]:
    latest = draw(_POSITIVE_PRICE)
    if positive_avg:
        older_item = st.one_of(
            st.none(),
            st.just(latest),
            st.just(0.0),
            st.just(-0.0),
            _POSITIVE_PRICE,
            st.floats(min_value=-1e6, max_value=1e6, allow_nan=False, allow_infinity=False),
        )
        older_window = draw(
            st.lists(older_item, min_size=0, max_size=4).filter(
                lambda xs: sum([latest, *(v for v in xs if v is not None)]) > 0
            )
        )
        tail = (
            draw(st.lists(st.one_of(st.none(), _FINITE_AMOUNT), min_size=0, max_size=3))
            if len(older_window) == 4
            else []
        )
        return [latest, *older_window, *tail]

    other_window = draw(
        st.lists(
            st.one_of(
                st.none(),
                st.just(0.0),
                st.just(-0.0),
                st.floats(min_value=-1e6, max_value=1e6, allow_nan=False, allow_infinity=False),
            ),
            min_size=0,
            max_size=3,
        )
    )
    deficit = draw(
        st.one_of(
            st.just(0.0),
            st.just(-0.0),
            st.floats(min_value=0.0, max_value=1e6, allow_nan=False, allow_infinity=False),
        )
    )
    needed = -(latest + sum(v for v in other_window if v is not None) + deficit)
    older_window = list(draw(st.permutations([*other_window, needed])))
    needed_idx = older_window.index(needed)
    total = sum(v for v in [latest, *older_window] if v is not None)
    if total > 0:
        adjusted = needed - total
        while (
            sum(
                v
                for v in [
                    latest,
                    *older_window[:needed_idx],
                    adjusted,
                    *older_window[needed_idx + 1 :],
                ]
                if v is not None
            )
            > 0
        ):
            adjusted = math.nextafter(adjusted, -math.inf)
        older_window[needed_idx] = adjusted
    tail = (
        draw(st.lists(st.one_of(st.none(), _FINITE_AMOUNT), min_size=0, max_size=3))
        if len(older_window) == 4
        else []
    )
    return [latest, *older_window, *tail]


@settings(deadline=None, max_examples=100)
@given(
    series=st.lists(st.one_of(st.none(), _FINITE_AMOUNT), min_size=0, max_size=8),
    treasury_rate=_PAYBACK_TREASURY_RATE,
    include_oe_row=st.booleans(),
)
def test_build_payback_missing_price_returns_none(
    series: list[float | None],
    treasury_rate: float | None,
    include_oe_row: bool,
) -> None:
    years, rows = _oe_payback_input(series)
    if not include_oe_row:
        rows = []
    assert (
        build_payback(
            price=None,
            years=years,
            rows=rows,
            treasury_rate_decimal=treasury_rate,
        )
        is None
    )


@settings(deadline=None, max_examples=100)
@given(
    price=_POSITIVE_PRICE,
    latest_oe=st.floats(min_value=-1e6, max_value=0.0, allow_nan=False, allow_infinity=False),
    older_oe=st.lists(st.one_of(st.none(), _FINITE_AMOUNT), min_size=0, max_size=5),
    treasury_rate=_PAYBACK_TREASURY_RATE,
)
def test_build_payback_non_positive_latest_does_not_pay_back(
    price: float,
    latest_oe: float,
    older_oe: list[float | None],
    treasury_rate: float | None,
) -> None:
    years, rows = _oe_payback_input([latest_oe, *older_oe])
    block = build_payback(
        price=price,
        years=years,
        rows=rows,
        treasury_rate_decimal=treasury_rate,
    )
    assert block is not None
    assert block["pays_back"] is False
    assert block["oe_per_share_latest"] == latest_oe
    assert block["oe_per_share_5y_avg"] is None
    assert block["oe_avg_years"] is None
    assert block["years_at_latest"] is None
    assert block["years_at_5y_avg"] is None
    assert block["years_conservative"] is None
    assert block["conservative_basis"] is None


@settings(deadline=None, max_examples=100)
@given(
    price=_POSITIVE_PRICE,
    series=_positive_latest_oe_series(positive_avg=True),
    treasury_rate=_PAYBACK_TREASURY_RATE,
)
def test_build_payback_positive_latest_and_positive_average(
    price: float,
    series: list[float | None],
    treasury_rate: float | None,
) -> None:
    years, rows = _oe_payback_input(series)
    block = build_payback(
        price=price,
        years=years,
        rows=rows,
        treasury_rate_decimal=treasury_rate,
    )
    assert block is not None
    latest_oe = series[0]
    assert latest_oe is not None
    present = [v for v in series[:5] if v is not None]
    expected_avg = sum(present) / len(present)
    expected_latest_years = round(price / latest_oe, 1)
    expected_treasury = (
        None if treasury_rate is None or treasury_rate <= 0 else round(1.0 / treasury_rate, 1)
    )

    assert block["price"] == float(price)
    assert block["pays_back"] is True
    assert block["oe_per_share_latest"] == latest_oe
    assert block["oe_per_share_5y_avg"] is not None
    assert math.isclose(block["oe_per_share_5y_avg"], expected_avg, rel_tol=1e-12, abs_tol=1e-12)
    assert block["oe_avg_years"] == len(present)
    assert block["years_at_latest"] == expected_latest_years
    assert block["years_at_5y_avg"] == round(price / block["oe_per_share_5y_avg"], 1)
    assert block["years_conservative"] == max(
        block["years_at_latest"],
        block["years_at_5y_avg"],
    )
    expected_basis = (
        f"{len(present)}y avg"
        if block["years_at_5y_avg"] >= block["years_at_latest"]
        else "latest"
    )
    assert block["conservative_basis"] == expected_basis
    assert block["treasury_years"] == expected_treasury


@settings(deadline=None, max_examples=100)
@given(
    price=_POSITIVE_PRICE,
    series=_positive_latest_oe_series(positive_avg=False),
    treasury_rate=_PAYBACK_TREASURY_RATE,
)
def test_build_payback_positive_latest_and_non_positive_average(
    price: float,
    series: list[float | None],
    treasury_rate: float | None,
) -> None:
    years, rows = _oe_payback_input(series)
    block = build_payback(
        price=price,
        years=years,
        rows=rows,
        treasury_rate_decimal=treasury_rate,
    )
    assert block is not None
    latest_oe = series[0]
    assert latest_oe is not None
    present = [v for v in series[:5] if v is not None]
    assert block["pays_back"] is True
    assert block["oe_per_share_latest"] == latest_oe
    assert block["oe_per_share_5y_avg"] is not None
    assert block["oe_per_share_5y_avg"] <= 0.0
    assert block["oe_avg_years"] == len(present)
    assert block["years_at_latest"] == round(price / latest_oe, 1)
    assert block["years_at_5y_avg"] is None
    assert block["years_conservative"] is None
    assert block["conservative_basis"] is None


@settings(deadline=None, max_examples=100)
@given(
    row_basis=st.dates(min_value=date(2010, 1, 1), max_value=date(2026, 12, 31)),
    shares=st.one_of(st.none(), _POSITIVE_SHARES),
    dps=st.one_of(st.none(), _POSITIVE_PRICE),
    non_after_days=st.lists(st.integers(min_value=-365, max_value=0), min_size=1, max_size=5),
    bad_ratio=st.sampled_from([0.0, -2.0, math.nan, math.inf, -math.inf]),
    basis_mode=st.sampled_from(["row_basis", "kwarg_basis", "no_basis"]),
)
def test_apply_market_splits_noop_for_prior_or_invalid_splits(
    row_basis: date,
    shares: float | None,
    dps: float | None,
    non_after_days: list[int],
    bad_ratio: float,
    basis_mode: str,
) -> None:
    row: StatementRow = {"shares": shares, "dividends_per_share": dps}
    if basis_mode == "row_basis":
        row["shares_basis_date"] = row_basis
    statements: dict[int, StatementRow] = {2024: row}
    original = copy.deepcopy(statements)
    prior_splits = [
        Split(row_basis + timedelta(days=offset), 2.0) for offset in non_after_days
    ]
    invalid_splits = [Split(row_basis + timedelta(days=1), bad_ratio)]
    if basis_mode == "no_basis":
        splits = [Split(row_basis + timedelta(days=1), 2.0), *prior_splits, *invalid_splits]
        apply_market_splits(statements, splits, basis=None)
    else:
        kwarg_basis = row_basis if basis_mode == "kwarg_basis" else None
        apply_market_splits(statements, prior_splits + invalid_splits, basis=kwarg_basis)
    assert statements == original


@settings(deadline=None, max_examples=100)
@given(
    row_basis=st.dates(min_value=date(2010, 1, 1), max_value=date(2026, 12, 31)),
    shares=st.one_of(st.none(), _POSITIVE_SHARES),
    dps=st.one_of(st.none(), _POSITIVE_PRICE),
    owner_earnings=_FINITE_AMOUNT,
    dividends=_FINITE_AMOUNT,
    prior_offsets=st.lists(st.integers(min_value=-365, max_value=0), max_size=3),
    ratios=st.lists(_SPLIT_RATIO, min_size=1, max_size=4),
    use_row_basis=st.booleans(),
)
def test_apply_market_splits_scaling_and_market_cap_dps_invariant(
    row_basis: date,
    shares: float | None,
    dps: float | None,
    owner_earnings: float,
    dividends: float,
    prior_offsets: list[int],
    ratios: list[float],
    use_row_basis: bool,
) -> None:
    row: StatementRow = {
        "shares": shares,
        "dividends_per_share": dps,
        "owner_earnings": owner_earnings,
        "dividends": dividends,
    }
    if use_row_basis:
        row["shares_basis_date"] = row_basis
    statements: dict[int, StatementRow] = {2024: row}
    prior_splits = [
        Split(row_basis + timedelta(days=offset), 5.0) for offset in prior_offsets
    ]
    post_splits = [
        Split(row_basis + timedelta(days=idx + 1), ratio)
        for idx, ratio in enumerate(ratios)
    ]
    total_factor = math.prod(ratios)
    apply_market_splits(
        statements,
        prior_splits + post_splits,
        basis=None if use_row_basis else row_basis,
    )

    new_shares = statements[2024]["shares"]
    new_dps = statements[2024]["dividends_per_share"]
    assert statements[2024]["owner_earnings"] == owner_earnings
    assert statements[2024]["dividends"] == dividends
    if shares is None:
        assert new_shares is None
    else:
        assert isinstance(new_shares, float)
        assert math.isclose(new_shares, shares * total_factor, rel_tol=1e-9, abs_tol=1e-9)
    if dps is None:
        assert new_dps is None
    else:
        assert isinstance(new_dps, float)
        assert math.isclose(new_dps, dps / total_factor, rel_tol=1e-9, abs_tol=1e-9)
    if shares is not None and dps is not None:
        assert isinstance(new_shares, float) and isinstance(new_dps, float)
        assert math.isclose(new_shares * new_dps, shares * dps, rel_tol=1e-9, abs_tol=1e-9)


@settings(deadline=None, max_examples=100)
@given(
    row_basis=st.dates(min_value=date(2010, 1, 1), max_value=date(2026, 12, 31)),
    shares=_POSITIVE_SHARES,
    dps=_POSITIVE_PRICE,
    ratio=_SPLIT_RATIO,
)
def test_apply_market_splits_round_trip(
    row_basis: date,
    shares: float,
    dps: float,
    ratio: float,
) -> None:
    statements: dict[int, StatementRow] = {
        2024: {
            "shares": shares,
            "dividends_per_share": dps,
            "shares_basis_date": row_basis,
        }
    }
    apply_market_splits(statements, [Split(row_basis + timedelta(days=1), ratio)])
    apply_market_splits(statements, [Split(row_basis + timedelta(days=2), 1.0 / ratio)])

    restored_shares = statements[2024]["shares"]
    restored_dps = statements[2024]["dividends_per_share"]
    assert isinstance(restored_shares, float)
    assert isinstance(restored_dps, float)
    assert math.isclose(restored_shares, shares, rel_tol=1e-9, abs_tol=1e-9)
    assert math.isclose(restored_dps, dps, rel_tol=1e-9, abs_tol=1e-9)


@settings(deadline=None, max_examples=100)
@given(end=st.dates(min_value=date(1900, 1, 1), max_value=date(2100, 12, 31)))
def test_fiscal_year_label_january_cutoff(end: date) -> None:
    expected = end.year - 1 if (end.month == 1 and end.day <= 7) else end.year
    assert fiscal_year_label(end) == expected


@settings(deadline=None, max_examples=100)
@given(
    valid_dates=st.lists(
        st.dates(min_value=date(2000, 1, 1), max_value=date(2030, 12, 31)),
        min_size=0,
        max_size=8,
    ),
    dei_date=st.dates(min_value=date(2031, 1, 1), max_value=date(2035, 12, 31)),
    invalid_filed=st.sampled_from([None, "", "not-a-date", 12345]),
)
def test_latest_filed_returns_max_us_gaap_filed_date(
    valid_dates: list[date],
    dei_date: date,
    invalid_filed: Any,
) -> None:
    assert latest_filed({}) is None
    us_gaap: dict[str, Any] = {
        "Revenues": {
            "units": {
                "USD": [
                    {"filed": d.isoformat(), "val": 1.0} for d in valid_dates[: len(valid_dates) // 2]
                ]
                + [{"filed": invalid_filed, "val": 2.0}]
            }
        },
        "WeightedAverageNumberOfDilutedSharesOutstanding": {
            "units": {
                "shares": [
                    {"filed": d.isoformat(), "val": 3.0} for d in valid_dates[len(valid_dates) // 2 :]
                ]
            }
        },
    }
    payload: dict[str, Any] = {
        "facts": {
            "us-gaap": us_gaap,
            "dei": {
                "EntityCommonStockSharesOutstanding": {
                    "units": {"shares": [{"filed": dei_date.isoformat(), "val": 4.0}]}
                }
            },
        }
    }
    expected = max(valid_dates) if valid_dates else None
    assert latest_filed(payload) == expected


def _fy_usd(fy: int, val: float) -> dict[str, Any]:
    return {
        "end": f"{fy}-12-31",
        "val": val,
        "fy": fy,
        "fp": "FY",
        "form": "10-K",
        "filed": f"{fy + 1}-02-01",
    }


def _us_gaap(**tags: list[dict[str, Any]]) -> dict[str, Any]:
    return {tag: {"units": {"USD": entries}} for tag, entries in tags.items()}


def _companyfacts(**tags: list[dict[str, Any]]) -> dict[str, Any]:
    return {"facts": {"us-gaap": _us_gaap(**tags)}}


_OPT_AMOUNT = st.one_of(st.none(), _FINITE_AMOUNT)
_BOUNDED_AMOUNT = st.floats(
    min_value=-1e6,
    max_value=1e6,
    allow_nan=False,
    allow_infinity=False,
)
_OPT_BOUNDED_AMOUNT = st.one_of(st.none(), _BOUNDED_AMOUNT)
_NON_NEG_DEBT = st.floats(
    min_value=0.0,
    max_value=1e9,
    allow_nan=False,
    allow_infinity=False,
)


@settings(deadline=None, max_examples=100)
@given(
    ltd=_NON_NEG_DEBT,
    stb=_NON_NEG_DEBT,
    debt_current=_NON_NEG_DEBT,
    cp=_NON_NEG_DEBT,
)
def test_compose_debt_ladder_priority_and_non_overlapping(
    ltd: float,
    stb: float,
    debt_current: float,
    cp: float,
) -> None:
    totals, states = compose_debt(
        _us_gaap(
            LongTermDebt=[_fy_usd(2024, ltd)],
            ShortTermBorrowings=[_fy_usd(2024, stb)],
            DebtCurrent=[_fy_usd(2024, debt_current)],
            CommercialPaper=[_fy_usd(2024, cp)],
        )
    )
    expected = ltd + stb
    assert math.isclose(totals[2024], expected, rel_tol=1e-9, abs_tol=1e-9)
    assert states[2024] == ("positive" if expected > 0 else "zero")


@settings(deadline=None, max_examples=100)
@given(
    revenue=st.floats(min_value=1.0, max_value=1e12, allow_nan=False, allow_infinity=False),
    interest=st.floats(min_value=0.0, max_value=1e10, allow_nan=False, allow_infinity=False),
)
def test_compose_debt_interest_materiality_downgrades_zero_only(
    revenue: float,
    interest: float,
) -> None:
    totals, states = compose_debt(
        _us_gaap(
            LongTermDebt=[_fy_usd(2024, 0.0)],
            Revenues=[_fy_usd(2024, revenue)],
            InterestExpense=[_fy_usd(2024, interest)],
        )
    )
    assert totals[2024] == 0.0
    expected_state = (
        "unknown" if interest > MATERIAL_INTEREST_PCT_OF_REVENUE * revenue else "zero"
    )
    assert states[2024] == expected_state


def _capex_gaap(
    sign: float,
    *,
    combined: float | None = None,
    ppe: float | None = None,
    productive: float | None = None,
    software: float | None = None,
) -> dict[str, Any]:
    tags: dict[str, list[dict[str, Any]]] = {}
    if combined is not None:
        tags["PaymentsToAcquirePropertyPlantAndEquipmentAndIntangibleAssets"] = [
            _fy_usd(2024, sign * combined)
        ]
    if ppe is not None:
        tags["PaymentsToAcquirePropertyPlantAndEquipment"] = [_fy_usd(2024, sign * ppe)]
    if productive is not None:
        tags["PaymentsToAcquireProductiveAssets"] = [_fy_usd(2024, sign * productive)]
    if software is not None:
        tags["PaymentsToDevelopSoftware"] = [_fy_usd(2024, sign * software)]
    return _us_gaap(**tags)


@settings(deadline=None, max_examples=100)
@given(
    combined=_FINITE_AMOUNT,
    ppe=_OPT_AMOUNT,
    productive=_OPT_AMOUNT,
    software=_OPT_AMOUNT,
)
def test_compose_capex_combined_wins_and_uses_abs(
    combined: float,
    ppe: float | None,
    productive: float | None,
    software: float | None,
) -> None:
    capex = _compose_capex(
        _capex_gaap(1.0, combined=combined, ppe=ppe, productive=productive, software=software)
    )
    assert capex[2024] == abs(combined)
    assert capex == _compose_capex(
        _capex_gaap(-1.0, combined=combined, ppe=ppe, productive=productive, software=software)
    )


@settings(deadline=None, max_examples=100)
@given(
    ppe=_OPT_AMOUNT,
    productive=_OPT_AMOUNT,
    software=_OPT_AMOUNT,
)
def test_compose_capex_ppe_productive_and_software_fallbacks(
    ppe: float | None,
    productive: float | None,
    software: float | None,
) -> None:
    capex = _compose_capex(_capex_gaap(1.0, ppe=ppe, productive=productive, software=software))
    assert capex == _compose_capex(
        _capex_gaap(-1.0, ppe=ppe, productive=productive, software=software)
    )
    sw = abs(software) if software is not None else 0.0
    if ppe is not None:
        expected = abs(ppe) + sw
    elif productive is not None:
        expected = abs(productive) + sw
    elif software is not None:
        expected = sw
    else:
        assert 2024 not in capex
        return

    scale = max(1.0, expected)
    assert capex[2024] >= 0.0
    assert math.isclose(capex[2024], expected, rel_tol=1e-9, abs_tol=1e-9 * scale)


@settings(deadline=None, max_examples=100)
@given(
    reported=_BOUNDED_AMOUNT,
    d_cash=_BOUNDED_AMOUNT,
    cfi=_BOUNDED_AMOUNT,
    cff=_BOUNDED_AMOUNT,
    fx=_BOUNDED_AMOUNT,
    ni=_BOUNDED_AMOUNT,
    da=_BOUNDED_AMOUNT,
    ar_prev=_BOUNDED_AMOUNT,
    ar_curr=_BOUNDED_AMOUNT,
)
def test_resolve_ocf_reported_wins_over_fallbacks(
    reported: float,
    d_cash: float,
    cfi: float,
    cff: float,
    fx: float,
    ni: float,
    da: float,
    ar_prev: float,
    ar_curr: float,
) -> None:
    us_gaap = _us_gaap(
        NetCashProvidedByUsedInOperatingActivities=[_fy_usd(2024, reported)],
        CashAndCashEquivalentsPeriodIncreaseDecrease=[_fy_usd(2024, d_cash)],
        NetCashProvidedByUsedInInvestingActivities=[_fy_usd(2024, cfi)],
        NetCashProvidedByUsedInFinancingActivities=[_fy_usd(2024, cff)],
        EffectOfExchangeRateOnCashAndCashEquivalents=[_fy_usd(2024, fx)],
        AccountsReceivableNetCurrent=[_fy_usd(2023, ar_prev), _fy_usd(2024, ar_curr)],
    )
    ocf = _resolve_ocf(us_gaap, {2024: ni}, {2024: da})
    assert ocf[2024] == reported


@settings(deadline=None, max_examples=100)
@given(
    d_cash=_BOUNDED_AMOUNT,
    cfi=_BOUNDED_AMOUNT,
    cff=_BOUNDED_AMOUNT,
    fx=_OPT_BOUNDED_AMOUNT,
    ni=_BOUNDED_AMOUNT,
    da=_BOUNDED_AMOUNT,
    ar_prev=_BOUNDED_AMOUNT,
    ar_curr=_BOUNDED_AMOUNT,
)
def test_resolve_ocf_cash_identity_fallback(
    d_cash: float,
    cfi: float,
    cff: float,
    fx: float | None,
    ni: float,
    da: float,
    ar_prev: float,
    ar_curr: float,
) -> None:
    tags: dict[str, list[dict[str, Any]]] = {
        "CashAndCashEquivalentsPeriodIncreaseDecrease": [_fy_usd(2024, d_cash)],
        "NetCashProvidedByUsedInInvestingActivities": [_fy_usd(2024, cfi)],
        "NetCashProvidedByUsedInFinancingActivities": [_fy_usd(2024, cff)],
        "AccountsReceivableNetCurrent": [_fy_usd(2023, ar_prev), _fy_usd(2024, ar_curr)],
    }
    if fx is not None:
        tags["EffectOfExchangeRateOnCashAndCashEquivalents"] = [_fy_usd(2024, fx)]
    ocf = _resolve_ocf(_us_gaap(**tags), {2024: ni}, {2024: da})
    fx_val = fx if fx is not None else 0.0
    expected = d_cash - cfi - cff - fx_val
    scale = max(1.0, abs(d_cash), abs(cfi), abs(cff), abs(fx_val))
    assert math.isclose(ocf[2024], expected, rel_tol=1e-9, abs_tol=1e-9 * scale)


@settings(deadline=None, max_examples=100)
@given(
    ni=_BOUNDED_AMOUNT,
    da=_BOUNDED_AMOUNT,
    ar_prev=_BOUNDED_AMOUNT,
    delta_ar=_BOUNDED_AMOUNT,
    inv_prev=_BOUNDED_AMOUNT,
    delta_inv=_BOUNDED_AMOUNT,
    ap_prev=_BOUNDED_AMOUNT,
    delta_ap=_BOUNDED_AMOUNT,
    pair_mask=st.integers(min_value=1, max_value=7),
)
def test_resolve_ocf_accrual_rebuild_wc_identity(
    ni: float,
    da: float,
    ar_prev: float,
    delta_ar: float,
    inv_prev: float,
    delta_inv: float,
    ap_prev: float,
    delta_ap: float,
    pair_mask: int,
) -> None:
    use_ar = bool(pair_mask & 1)
    use_inv = bool(pair_mask & 2)
    use_ap = bool(pair_mask & 4)
    tags: dict[str, list[dict[str, Any]]] = {}
    if use_ar:
        tags["AccountsReceivableNetCurrent"] = [
            _fy_usd(2023, ar_prev),
            _fy_usd(2024, ar_prev + delta_ar),
        ]
    if use_inv:
        tags["InventoryNet"] = [
            _fy_usd(2023, inv_prev),
            _fy_usd(2024, inv_prev + delta_inv),
        ]
    if use_ap:
        tags["AccountsPayableCurrent"] = [
            _fy_usd(2023, ap_prev),
            _fy_usd(2024, ap_prev + delta_ap),
        ]

    ocf = _resolve_ocf(_us_gaap(**tags), {2024: ni}, {2024: da})
    expected = (
        ni
        + da
        - (delta_ar if use_ar else 0.0)
        - (delta_inv if use_inv else 0.0)
        + (delta_ap if use_ap else 0.0)
    )
    scale = max(
        1.0,
        abs(ni),
        abs(da),
        abs(ar_prev),
        abs(delta_ar),
        abs(inv_prev),
        abs(delta_inv),
        abs(ap_prev),
        abs(delta_ap),
    )
    assert math.isclose(ocf[2024], expected, rel_tol=1e-9, abs_tol=1e-9 * scale)


@settings(deadline=None, max_examples=100)
@given(
    ni=_BOUNDED_AMOUNT,
    da=_BOUNDED_AMOUNT,
    d_cash=_OPT_BOUNDED_AMOUNT,
    cfi=_OPT_BOUNDED_AMOUNT,
    single_year=st.sampled_from([2023, 2024]),
    ar_val=_OPT_BOUNDED_AMOUNT,
    inv_val=_OPT_BOUNDED_AMOUNT,
    ap_val=_OPT_BOUNDED_AMOUNT,
)
def test_resolve_ocf_refuses_ni_plus_da_without_wc_pairs(
    ni: float,
    da: float,
    d_cash: float | None,
    cfi: float | None,
    single_year: int,
    ar_val: float | None,
    inv_val: float | None,
    ap_val: float | None,
) -> None:
    tags: dict[str, list[dict[str, Any]]] = {}
    if d_cash is not None:
        tags["CashAndCashEquivalentsPeriodIncreaseDecrease"] = [_fy_usd(2024, d_cash)]
    if cfi is not None:
        tags["NetCashProvidedByUsedInInvestingActivities"] = [_fy_usd(2024, cfi)]
    if ar_val is not None:
        tags["AccountsReceivableNetCurrent"] = [_fy_usd(single_year, ar_val)]
    if inv_val is not None:
        tags["InventoryNet"] = [_fy_usd(single_year, inv_val)]
    if ap_val is not None:
        tags["AccountsPayableCurrent"] = [_fy_usd(single_year, ap_val)]

    ocf = _resolve_ocf(_us_gaap(**tags), {2024: ni}, {2024: da})
    assert 2024 not in ocf


@settings(deadline=None, max_examples=100)
@given(
    ni_2023=_BOUNDED_AMOUNT,
    ni_2024=_BOUNDED_AMOUNT,
    ocf_val=_OPT_BOUNDED_AMOUNT,
    capex_val=_OPT_BOUNDED_AMOUNT,
    da_val=_OPT_BOUNDED_AMOUNT,
)
def test_map_statements_financial_sets_owner_earnings_to_net_income(
    ni_2023: float,
    ni_2024: float,
    ocf_val: float | None,
    capex_val: float | None,
    da_val: float | None,
) -> None:
    tags: dict[str, list[dict[str, Any]]] = {
        "NetIncomeLoss": [_fy_usd(2023, ni_2023), _fy_usd(2024, ni_2024)],
    }
    if ocf_val is not None:
        tags["NetCashProvidedByUsedInOperatingActivities"] = [_fy_usd(2024, ocf_val)]
    if capex_val is not None:
        tags["PaymentsToAcquirePropertyPlantAndEquipment"] = [_fy_usd(2024, capex_val)]
    if da_val is not None:
        tags["DepreciationAndAmortization"] = [_fy_usd(2024, da_val)]

    _, statements = map_companyfacts_to_statements(_companyfacts(**tags), financial=True)
    assert statements[2023]["owner_earnings"] == ni_2023
    assert statements[2024]["owner_earnings"] == ni_2024


@settings(deadline=None, max_examples=100)
@given(
    ni=_BOUNDED_AMOUNT,
    ocf_val=_BOUNDED_AMOUNT,
    capex_val=_BOUNDED_AMOUNT,
    da_val=_BOUNDED_AMOUNT,
    maint_mode=st.sampled_from(["both", "capex_only", "da_only"]),
)
def test_map_statements_nonfinancial_ocf_minus_maint(
    ni: float,
    ocf_val: float,
    capex_val: float,
    da_val: float,
    maint_mode: str,
) -> None:
    tags: dict[str, list[dict[str, Any]]] = {
        "NetIncomeLoss": [_fy_usd(2024, ni)],
        "NetCashProvidedByUsedInOperatingActivities": [_fy_usd(2024, ocf_val)],
    }
    if maint_mode in ("both", "capex_only"):
        tags["PaymentsToAcquirePropertyPlantAndEquipment"] = [_fy_usd(2024, capex_val)]
    if maint_mode in ("both", "da_only"):
        tags["DepreciationAndAmortization"] = [_fy_usd(2024, da_val)]

    _, statements = map_companyfacts_to_statements(_companyfacts(**tags), financial=False)
    if maint_mode == "both":
        maint = min(abs(capex_val), abs(da_val))
    elif maint_mode == "capex_only":
        maint = abs(capex_val)
    else:
        maint = abs(da_val)

    expected = ocf_val - maint
    actual = statements[2024]["owner_earnings"]
    assert actual is not None
    scale = max(1.0, abs(ocf_val), maint)
    assert math.isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-9 * scale)


@settings(deadline=None, max_examples=100)
@given(
    ni=_BOUNDED_AMOUNT,
    ocf_val=_BOUNDED_AMOUNT,
    capex_val=_OPT_BOUNDED_AMOUNT,
    da_val=_OPT_BOUNDED_AMOUNT,
    missing_mode=st.sampled_from(["no_ocf", "no_maint", "neither"]),
)
def test_map_statements_missing_ocf_or_maint_yields_none(
    ni: float,
    ocf_val: float,
    capex_val: float | None,
    da_val: float | None,
    missing_mode: str,
) -> None:
    tags: dict[str, list[dict[str, Any]]] = {
        "NetIncomeLoss": [_fy_usd(2024, ni)],
    }
    if missing_mode == "no_maint":
        tags["NetCashProvidedByUsedInOperatingActivities"] = [_fy_usd(2024, ocf_val)]
    elif missing_mode == "no_ocf":
        if capex_val is not None:
            tags["PaymentsToAcquirePropertyPlantAndEquipment"] = [_fy_usd(2024, capex_val)]
        if da_val is not None:
            tags["DepreciationAndAmortization"] = [_fy_usd(2024, da_val)]

    _, statements = map_companyfacts_to_statements(_companyfacts(**tags), financial=False)
    assert statements[2024]["owner_earnings"] is None


@settings(deadline=None, max_examples=100)
@given(
    raw=st.text(
        alphabet=st.characters(
            whitelist_categories=("L", "N", "P", "S", "Zs"),
        ),
        min_size=0,
        max_size=14,
    )
)
def test_analyze_ticker_validation_rejects_invalid_strings(raw: str) -> None:
    normalized = raw.upper().strip()
    is_valid = bool(normalized) and len(normalized) <= 8 and normalized.replace(".", "").isalnum()
    if is_valid:
        out = sources.analyze(raw, prefer_fixture=True)
        assert out["ticker"] == normalized
        assert out["source"] == "fixture"
    else:
        with pytest.raises(ValueError, match="invalid ticker"):
            sources.analyze(raw, prefer_fixture=True)
