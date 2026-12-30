"""Property-based tests for owner earnings, metrics, payback, screen, and EDGAR normalization."""

from __future__ import annotations

import copy
import io
import itertools
import json
import math
import re
from collections import OrderedDict
from datetime import UTC, date, datetime, timedelta
from typing import Any, cast
from unittest.mock import patch

import pytest
from hypothesis import assume, example, given, settings
from hypothesis import strategies as st
from hypothesis.stateful import (
    RuleBasedStateMachine,
    initialize,
    invariant,
    precondition,
    rule,
    run_state_machine_as_test,
)

from app import (
    backtest,
    quote,
    screen,
    share_classes,
    sic_peers,
    sources,
    sp1500_map,
    us_taxonomy,
)
from app.classification import sic_division
from app.edgar import (
    _FY_META_KEY,
    _KEEP_US_GAAP_TAGS,
    _LATEST_FILED_KEY,
    _MATURITY_PREFIX,
    MATERIAL_INTEREST_PCT_OF_REVENUE,
    _CompanyfactsMemCache,
    _compose_capex,
    _owner_earnings,
    _resolve_ocf,
    _stream_parse_companyfacts,
    apply_market_splits,
    compose_debt,
    fiscal_year_label,
    latest_filed,
    map_companyfacts_to_statements,
    merge_predecessor_facts,
    normalize_fiscal_years,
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
from app.tags import (
    DISPOSAL_GROUP_CASH_TAG,
    LABELED_CASH_TAGS,
    RESTRICTED_CASH_TAG,
    TAG_PREFS,
)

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


_POS_DEBT = st.floats(
    min_value=0.01,
    max_value=1e9,
    allow_nan=False,
    allow_infinity=False,
)
_OPT_POS_DEBT = st.one_of(st.none(), _POS_DEBT)
_DEBT_TOTAL_TAG_SET = frozenset(
    {
        "LongTermDebt",
        "DebtLongtermAndShorttermCombinedAmount",
        "LongTermDebtAndCapitalLeaseObligations",
        "DebtInstrumentCarryingAmount",
    }
)
_PARTIAL_DEBT_TAGS = tuple(
    tag for tag in TAG_PREFS["debt_ladder"] if tag not in _DEBT_TOTAL_TAG_SET
)
_OVERLAPPING_NOTES_TAGS = (
    "ConvertibleLongTermNotesPayable",
    "ConvertibleDebtNoncurrent",
    "NotesPayable",
    "SeniorNotes",
    "UnsecuredDebt",
    "UnsecuredLongTermDebt",
    "OtherLongTermDebtNoncurrent",
)


@settings(deadline=None, max_examples=100)
@given(
    values=st.tuples(
        _OPT_POS_DEBT,
        _OPT_POS_DEBT,
        _OPT_POS_DEBT,
        _OPT_POS_DEBT,
        _OPT_POS_DEBT,
        _OPT_POS_DEBT,
    ).filter(any),
)
def test_compose_debt_noncurrent_plus_maturities_and_short_term(
    values: tuple[float | None, ...],
) -> None:
    lt_nc, lt_cap, cur_mat, cur_cap, stb, cp = values
    tags: dict[str, list[dict[str, Any]]] = {}
    for tag, val in (
        ("LongTermDebtNoncurrent", lt_nc),
        ("LongTermDebtAndCapitalLeaseObligations", lt_cap),
        ("LongTermDebtCurrent", cur_mat),
        ("LongTermDebtAndCapitalLeaseObligationsCurrent", cur_cap),
        ("ShortTermBorrowings", stb),
        ("CommercialPaper", cp),
    ):
        if val is not None:
            tags[tag] = [_fy_usd(2024, val)]

    totals, states = compose_debt(_us_gaap(**tags))
    expected_noncurrent = lt_nc if lt_nc is not None else (lt_cap or 0.0)
    expected_current = cur_mat if cur_mat is not None else (cur_cap or 0.0)
    expected_short = (
        0.0
        if cur_mat is not None and stb is not None and cur_mat == stb
        else (stb if stb is not None else (cp or 0.0))
    )
    expected = expected_noncurrent + expected_current + expected_short
    assert math.isclose(totals[2024], expected, rel_tol=1e-9, abs_tol=1e-9)
    assert states[2024] == "positive"


@settings(deadline=None, max_examples=100)
@given(
    noncurrent=_OPT_POS_DEBT,
    debt_current=_POS_DEBT,
    cur_mat=_OPT_POS_DEBT,
    cur_cap=_OPT_POS_DEBT,
    stb=_OPT_POS_DEBT,
    cp=_OPT_POS_DEBT,
)
def test_compose_debt_debt_current_replaces_maturities_and_short_borrowings(
    noncurrent: float | None,
    debt_current: float,
    cur_mat: float | None,
    cur_cap: float | None,
    stb: float | None,
    cp: float | None,
) -> None:
    tags: dict[str, list[dict[str, Any]]] = {
        "DebtCurrent": [_fy_usd(2024, debt_current)],
    }
    for tag, val in (
        ("LongTermDebtNoncurrent", noncurrent),
        ("LongTermDebtCurrent", cur_mat),
        ("LongTermDebtAndCapitalLeaseObligationsCurrent", cur_cap),
        ("ShortTermBorrowings", stb),
        ("CommercialPaper", cp),
    ):
        if val is not None:
            tags[tag] = [_fy_usd(2024, val)]

    totals, states = compose_debt(_us_gaap(**tags))
    expected = (noncurrent or 0.0) + debt_current
    assert math.isclose(totals[2024], expected, rel_tol=1e-9, abs_tol=1e-9)
    assert states[2024] == "positive"


@settings(deadline=None, max_examples=100)
@given(
    liabilities=_FINITE_AMOUNT,
    revenue=st.floats(min_value=1.0, max_value=1e12, allow_nan=False, allow_infinity=False),
    interest_tag=st.sampled_from(TAG_PREFS["debt_interest"]),
    mode=st.sampled_from(["none", "at_boundary", "below", "above"]),
    fraction=st.floats(min_value=0.0, max_value=0.999, allow_nan=False, allow_infinity=False),
    excess_mult=st.floats(min_value=1.001, max_value=10.0, allow_nan=False, allow_infinity=False),
    sign=st.sampled_from([-1.0, 1.0]),
)
def test_compose_debt_liabilities_without_ladder_yields_no_total_and_zero_unless_downgraded(
    liabilities: float,
    revenue: float,
    interest_tag: str,
    mode: str,
    fraction: float,
    excess_mult: float,
    sign: float,
) -> None:
    tags: dict[str, list[dict[str, Any]]] = {
        "Liabilities": [_fy_usd(2024, liabilities)],
        "Revenues": [_fy_usd(2024, revenue)],
    }
    threshold = MATERIAL_INTEREST_PCT_OF_REVENUE * revenue
    if mode == "at_boundary":
        tags[interest_tag] = [_fy_usd(2024, sign * threshold)]
    elif mode == "below":
        tags[interest_tag] = [_fy_usd(2024, sign * fraction * threshold)]
    elif mode == "above":
        tags[interest_tag] = [_fy_usd(2024, sign * excess_mult * threshold)]

    totals, states = compose_debt(_us_gaap(**tags))
    assert 2024 not in totals
    assert states[2024] == ("unknown" if mode == "above" else "zero")


@settings(deadline=None, max_examples=100)
@given(
    revenue=_OPT_AMOUNT,
    net_income=_OPT_AMOUNT,
    interest=_OPT_AMOUNT,
)
def test_compose_debt_no_ladder_and_no_liabilities_yields_empty(
    revenue: float | None,
    net_income: float | None,
    interest: float | None,
) -> None:
    tags: dict[str, list[dict[str, Any]]] = {}
    if revenue is not None:
        tags["Revenues"] = [_fy_usd(2024, revenue)]
    if net_income is not None:
        tags["NetIncomeLoss"] = [_fy_usd(2024, net_income)]
    if interest is not None:
        tags["InterestExpense"] = [_fy_usd(2024, interest)]

    totals, states = compose_debt(_us_gaap(**tags))
    assert totals == {}
    assert states == {}


@settings(deadline=None, max_examples=100)
@given(
    partial_tags=st.lists(
        st.sampled_from(_PARTIAL_DEBT_TAGS),
        min_size=1,
        max_size=4,
        unique=True,
    ),
    liabilities=_OPT_BOUNDED_AMOUNT,
    revenue=st.floats(min_value=1.0, max_value=1e12, allow_nan=False, allow_infinity=False),
    interest_mode=st.sampled_from(["none", "immaterial", "material"]),
)
def test_compose_debt_partial_zero_with_and_without_liabilities_and_interest(
    partial_tags: list[str],
    liabilities: float | None,
    revenue: float,
    interest_mode: str,
) -> None:
    tags: dict[str, list[dict[str, Any]]] = {
        tag: [_fy_usd(2024, 0.0)] for tag in partial_tags
    }
    tags["Revenues"] = [_fy_usd(2024, revenue)]
    if liabilities is not None:
        tags["Liabilities"] = [_fy_usd(2024, liabilities)]
    if interest_mode == "immaterial":
        tags["InterestExpense"] = [
            _fy_usd(2024, 0.5 * MATERIAL_INTEREST_PCT_OF_REVENUE * revenue)
        ]
    elif interest_mode == "material":
        tags["InterestExpense"] = [
            _fy_usd(2024, 2.0 * MATERIAL_INTEREST_PCT_OF_REVENUE * revenue)
        ]

    totals, states = compose_debt(_us_gaap(**tags))
    assert totals[2024] == 0.0
    expected_state = (
        "zero" if liabilities is not None and interest_mode != "material" else "unknown"
    )
    assert states[2024] == expected_state


@settings(deadline=None, max_examples=100)
@given(
    zero_mode=st.sampled_from(
        ["liabilities_only", "explicit_total_zero", "partial_zero_with_liabilities"]
    ),
    total_tag=st.sampled_from(sorted(_DEBT_TOTAL_TAG_SET)),
    interest_tag=st.sampled_from(TAG_PREFS["debt_interest"]),
    interest=st.floats(min_value=1e-4, max_value=1e6, allow_nan=False, allow_infinity=False),
    rev_mode=st.sampled_from(["missing", "zero", "negative"]),
    neg_rev=st.floats(min_value=-1e6, max_value=-1.0, allow_nan=False, allow_infinity=False),
)
def test_compose_debt_missing_revenue_with_positive_interest_downgrades_zero(
    zero_mode: str,
    total_tag: str,
    interest_tag: str,
    interest: float,
    rev_mode: str,
    neg_rev: float,
) -> None:
    tags: dict[str, list[dict[str, Any]]] = {
        interest_tag: [_fy_usd(2024, interest)],
    }
    if zero_mode == "liabilities_only":
        tags["Liabilities"] = [_fy_usd(2024, 500.0)]
    elif zero_mode == "explicit_total_zero":
        tags[total_tag] = [_fy_usd(2024, 0.0)]
    else:
        tags["Liabilities"] = [_fy_usd(2024, 500.0)]
        tags["ShortTermBorrowings"] = [_fy_usd(2024, 0.0)]
    if rev_mode == "zero":
        tags["Revenues"] = [_fy_usd(2024, 0.0)]
    elif rev_mode == "negative":
        tags["Revenues"] = [_fy_usd(2024, neg_rev)]

    _totals, states = compose_debt(_us_gaap(**tags))
    assert states[2024] == "unknown"


@settings(deadline=None, max_examples=100)
@given(
    zero_mode=st.sampled_from(["liabilities_only", "explicit_total_zero"]),
    revenue=st.floats(min_value=1.0, max_value=1e12, allow_nan=False, allow_infinity=False),
    net_interest=st.floats(min_value=-1e10, max_value=1e10, allow_nan=False, allow_infinity=False),
)
def test_compose_debt_interest_income_expense_net_sign(
    zero_mode: str,
    revenue: float,
    net_interest: float,
) -> None:
    tags: dict[str, list[dict[str, Any]]] = {
        "Revenues": [_fy_usd(2024, revenue)],
        "InterestIncomeExpenseNet": [_fy_usd(2024, net_interest)],
    }
    if zero_mode == "liabilities_only":
        tags["Liabilities"] = [_fy_usd(2024, 500.0)]
    else:
        tags["LongTermDebt"] = [_fy_usd(2024, 0.0)]

    _totals, states = compose_debt(_us_gaap(**tags))
    is_material_expense = (
        net_interest < 0
        and abs(net_interest) > MATERIAL_INTEREST_PCT_OF_REVENUE * revenue
    )
    assert states[2024] == ("unknown" if is_material_expense else "zero")


@settings(deadline=None, max_examples=100)
@given(
    zero_mode=st.sampled_from(["liabilities_only", "explicit_total_zero"]),
    suffix=st.sampled_from(
        [
            "NextTwelveMonths",
            "InYearTwo",
            "InYearThree",
            "InYearFour",
            "InYearFive",
            "AfterYearFive",
            "RemainderOfFiscalYear",
        ]
    ),
    maturity_val=st.floats(min_value=0.0, max_value=1e9, allow_nan=False, allow_infinity=False),
    revenue=st.floats(min_value=1e6, max_value=1e12, allow_nan=False, allow_infinity=False),
)
def test_compose_debt_maturity_schedule_blocks_zero_without_threshold(
    zero_mode: str,
    suffix: str,
    maturity_val: float,
    revenue: float,
) -> None:
    tags: dict[str, list[dict[str, Any]]] = {
        "Revenues": [_fy_usd(2024, revenue)],
        f"LongTermDebtMaturitiesRepaymentsOfPrincipal{suffix}": [
            _fy_usd(2024, maturity_val)
        ],
    }
    if zero_mode == "liabilities_only":
        tags["Liabilities"] = [_fy_usd(2024, 500.0)]
    else:
        tags["LongTermDebt"] = [_fy_usd(2024, 0.0)]

    totals, states = compose_debt(_us_gaap(**tags))
    if zero_mode == "liabilities_only":
        assert 2024 not in totals
    else:
        assert totals[2024] == 0.0
    assert states[2024] == ("unknown" if maturity_val > 0 else "zero")


@settings(deadline=None, max_examples=100)
@given(
    long_vals=st.dictionaries(
        st.sampled_from(_OVERLAPPING_NOTES_TAGS),
        _POS_DEBT,
        min_size=2,
        max_size=5,
    ),
    short_vals=st.dictionaries(
        st.sampled_from(("OtherShortTermBorrowings", "LineOfCredit")),
        _POS_DEBT,
        min_size=0,
        max_size=2,
    ),
)
def test_compose_debt_overlapping_notes_take_max_not_sum(
    long_vals: dict[str, float],
    short_vals: dict[str, float],
) -> None:
    tags: dict[str, list[dict[str, Any]]] = {
        tag: [_fy_usd(2024, val)] for tag, val in {**long_vals, **short_vals}.items()
    }
    totals, states = compose_debt(_us_gaap(**tags))
    expected = max(long_vals.values()) + (
        max(short_vals.values()) if short_vals else 0.0
    )
    assert math.isclose(totals[2024], expected, rel_tol=1e-9, abs_tol=1e-9)
    assert totals[2024] < sum(long_vals.values()) + sum(short_vals.values())
    assert states[2024] == "positive"


@settings(deadline=None, max_examples=100)
@given(
    combined_tag=st.sampled_from(
        ("DebtLongtermAndShorttermCombinedAmount", "DebtInstrumentCarryingAmount")
    ),
    ltd=_POS_DEBT,
    extra=st.floats(min_value=0.0, max_value=1e9, allow_nan=False, allow_infinity=False),
)
def test_compose_debt_combined_tag_wins_over_smaller_long_term_debt(
    combined_tag: str,
    ltd: float,
    extra: float,
) -> None:
    combined = ltd + extra
    totals, states = compose_debt(
        _us_gaap(
            **{
                combined_tag: [_fy_usd(2024, combined)],
                "LongTermDebt": [_fy_usd(2024, ltd)],
            }
        )
    )
    assert math.isclose(totals[2024], combined, rel_tol=1e-9, abs_tol=1e-9)
    assert states[2024] == "positive"


@settings(deadline=None, max_examples=100)
@given(
    ni=_BOUNDED_AMOUNT,
    reported_liab=st.floats(min_value=0.0, max_value=1e9, allow_nan=False, allow_infinity=False),
    lae=_BOUNDED_AMOUNT,
    equity=_BOUNDED_AMOUNT,
    liab_current=_BOUNDED_AMOUNT,
    debt_frac=st.floats(min_value=0.0, max_value=1.0, allow_nan=False, allow_infinity=False),
)
def test_map_statements_reported_liabilities_wins_over_residual_and_current(
    ni: float,
    reported_liab: float,
    lae: float,
    equity: float,
    liab_current: float,
    debt_frac: float,
) -> None:
    debt = debt_frac * reported_liab
    _, statements = map_companyfacts_to_statements(
        _companyfacts(
            NetIncomeLoss=[_fy_usd(2024, ni)],
            Liabilities=[_fy_usd(2024, reported_liab)],
            LiabilitiesAndStockholdersEquity=[_fy_usd(2024, lae)],
            StockholdersEquity=[_fy_usd(2024, equity)],
            LiabilitiesCurrent=[_fy_usd(2024, liab_current)],
            LongTermDebt=[_fy_usd(2024, debt)],
        )
    )
    assert statements[2024]["total_liabilities"] == reported_liab


@settings(deadline=None, max_examples=100)
@given(
    ni=_BOUNDED_AMOUNT,
    se=_BOUNDED_AMOUNT,
    nci_equity=_OPT_BOUNDED_AMOUNT,
    liab_current=_OPT_BOUNDED_AMOUNT,
    debt=st.floats(min_value=0.0, max_value=1e6, allow_nan=False, allow_infinity=False),
    headroom=st.floats(min_value=1.0, max_value=1e6, allow_nan=False, allow_infinity=False),
)
def test_map_statements_liabilities_residual_uses_nci_else_stockholders_equity(
    ni: float,
    se: float,
    nci_equity: float | None,
    liab_current: float | None,
    debt: float,
    headroom: float,
) -> None:
    used_equity = nci_equity if nci_equity is not None else se
    lae = used_equity + debt + headroom
    tags: dict[str, list[dict[str, Any]]] = {
        "NetIncomeLoss": [_fy_usd(2024, ni)],
        "LiabilitiesAndStockholdersEquity": [_fy_usd(2024, lae)],
        "StockholdersEquity": [_fy_usd(2024, se)],
        "LongTermDebt": [_fy_usd(2024, debt)],
    }
    if nci_equity is not None:
        tags["StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"] = [
            _fy_usd(2024, nci_equity)
        ]
    if liab_current is not None:
        tags["LiabilitiesCurrent"] = [_fy_usd(2024, liab_current)]

    _, statements = map_companyfacts_to_statements(_companyfacts(**tags))
    actual = statements[2024]["total_liabilities"]
    expected = lae - used_equity
    assert actual is not None
    scale = max(1.0, abs(lae), abs(used_equity))
    assert math.isclose(actual, expected, rel_tol=1e-9, abs_tol=1e-9 * scale)
    assert statements[2024]["equity"] == se


@settings(deadline=None, max_examples=100)
@given(
    ni=_BOUNDED_AMOUNT,
    liab_current=_OPT_BOUNDED_AMOUNT,
    missing_side=st.sampled_from(["missing_equity", "missing_lae", "missing_both"]),
    se=_BOUNDED_AMOUNT,
    lae=_BOUNDED_AMOUNT,
)
def test_map_statements_liabilities_neither_path_yields_none(
    ni: float,
    liab_current: float | None,
    missing_side: str,
    se: float,
    lae: float,
) -> None:
    tags: dict[str, list[dict[str, Any]]] = {
        "NetIncomeLoss": [_fy_usd(2024, ni)],
    }
    if liab_current is not None:
        tags["LiabilitiesCurrent"] = [_fy_usd(2024, liab_current)]
    if missing_side == "missing_lae":
        tags["StockholdersEquity"] = [_fy_usd(2024, se)]
    elif missing_side == "missing_equity":
        tags["LiabilitiesAndStockholdersEquity"] = [_fy_usd(2024, lae)]

    _, statements = map_companyfacts_to_statements(_companyfacts(**tags))
    assert statements[2024]["total_liabilities"] is None


@settings(deadline=None, max_examples=100)
@given(
    ni=_BOUNDED_AMOUNT,
    debt=st.floats(min_value=1.0, max_value=1e6, allow_nan=False, allow_infinity=False),
    deficit=st.floats(min_value=1.0, max_value=1e6, allow_nan=False, allow_infinity=False),
    path=st.sampled_from(["reported", "residual"]),
    equity=_BOUNDED_AMOUNT,
)
def test_map_statements_liabilities_below_debt_yields_none(
    ni: float,
    debt: float,
    deficit: float,
    path: str,
    equity: float,
) -> None:
    tags: dict[str, list[dict[str, Any]]] = {
        "NetIncomeLoss": [_fy_usd(2024, ni)],
        "LongTermDebt": [_fy_usd(2024, debt)],
    }
    if path == "reported":
        tags["Liabilities"] = [_fy_usd(2024, debt - deficit)]
    else:
        tags["StockholdersEquity"] = [_fy_usd(2024, equity)]
        tags["LiabilitiesAndStockholdersEquity"] = [
            _fy_usd(2024, equity + debt - deficit)
        ]

    _, statements = map_companyfacts_to_statements(_companyfacts(**tags))
    assert statements[2024]["total_liabilities"] is None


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


_SCREEN_AMOUNT = st.one_of(
    st.just(0.0),
    st.floats(min_value=1e-2, max_value=1e6, allow_nan=False, allow_infinity=False),
    st.floats(min_value=-1e6, max_value=-1e-2, allow_nan=False, allow_infinity=False),
)
_SCREEN_POS_AMOUNT = st.floats(
    min_value=1.0,
    max_value=1e6,
    allow_nan=False,
    allow_infinity=False,
)
_SCREEN_OPT_AMOUNT = st.one_of(st.none(), _SCREEN_AMOUNT)
_SCREEN_SHARES = st.floats(
    min_value=1.0,
    max_value=1e6,
    allow_nan=False,
    allow_infinity=False,
)
_SCREEN_OPT_SHARES = st.one_of(st.none(), st.just(0.0), _SCREEN_SHARES)
_DEBT_STATES = st.sampled_from(["positive", "zero", "unknown", "n/a"])
_UTC_DATETIMES = st.datetimes(
    min_value=datetime(2020, 1, 1),
    max_value=datetime(2030, 12, 31),
    timezones=st.just(UTC),
)


@st.composite
def _screen_stmt(
    draw: st.DrawFn,
    *,
    debt_state: str | None = None,
) -> StatementRow:
    row: StatementRow = {
        "owner_earnings": draw(_SCREEN_OPT_AMOUNT),
        "shares": draw(_SCREEN_OPT_SHARES),
        "net_income": draw(_SCREEN_OPT_AMOUNT),
        "revenue": draw(_SCREEN_OPT_AMOUNT),
        "debt": draw(_SCREEN_OPT_AMOUNT),
        "equity": draw(_SCREEN_OPT_AMOUNT),
    }
    if debt_state is not None:
        row["debt_state"] = debt_state
    return row


def _screen_row(
    years: list[int],
    statements: dict[int, StatementRow],
    *,
    price: float,
) -> dict[str, Any]:
    row, reason = screen._row_or_reason(
        "TEST",
        years=years,
        statements=statements,
        company_name="Test Co",
        quote={"price": price, "as_of": "2026-01-01"},
        financial=False,
    )
    assert reason is None
    assert row is not None
    return row


def _served_stale(built_at: datetime, now: datetime) -> bool:
    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return now if tz is None else now.astimezone(tz)

    payload: dict[str, Any] = {
        "universe": "sp500",
        "count": 0,
        "skipped": 0,
        "built_at": built_at.isoformat(),
        "price_as_of": "2026-11-20",
        "stale": False,
        "error": None,
        "rows": [],
    }
    with patch("app.screen.datetime", FrozenDatetime):
        return bool(screen._serve(payload)["stale"])


def _seq_sum(values: list[float]) -> float:
    total = 0.0
    for value in values:
        total += value
    return total


def _non_positive_lead(others: list[float], deficit: float) -> float:
    lead = -(sum(others) + deficit)
    for _ in range(8):
        total = _seq_sum([lead, *others])
        if total <= 0.0:
            return lead
        lead -= total + max(1.0, abs(total)) * 1e-9
    return lead


def _expected_stale_cutoff(now: datetime) -> datetime:
    ref = now.astimezone(UTC)
    for days_back in range(7):
        day = ref.date() - timedelta(days=days_back)
        if day.weekday() < 5:
            run = datetime(day.year, day.month, day.day, 22, 0, 0, tzinfo=UTC)
            if run + timedelta(hours=12) < ref:
                return run
    raise AssertionError("no weekday run within 7 days")


@settings(deadline=None, max_examples=100)
@given(
    statements=st.dictionaries(
        st.integers(min_value=2010, max_value=2030),
        _screen_stmt(debt_state="positive"),
        min_size=1,
        max_size=10,
    ),
    extra_dups=st.lists(st.integers(min_value=0, max_value=9), max_size=5),
    price=_POSITIVE_PRICE,
    latest_debt_state=_DEBT_STATES,
)
def test_row_or_reason_uses_at_most_newest_five_years(
    statements: dict[int, StatementRow],
    extra_dups: list[int],
    price: float,
    latest_debt_state: str,
) -> None:
    all_years = sorted(statements)
    newest_five = sorted(all_years, reverse=True)[:5]
    statements[newest_five[0]]["debt_state"] = latest_debt_state
    years_arg = list(all_years) + [all_years[i % len(all_years)] for i in extra_dups]

    row_all = _screen_row(years_arg, statements, price=price)
    row_five = _screen_row(
        newest_five,
        {y: statements[y] for y in newest_five},
        price=price,
    )

    assert row_all == row_five
    assert row_all["years"] == len(newest_five)
    assert 1 <= row_all["years"] <= 5
    assert row_all["fy"] == newest_five[0]


@settings(deadline=None, max_examples=100)
@given(
    window_stmts=st.lists(_screen_stmt(), min_size=1, max_size=5),
    price=_POSITIVE_PRICE,
    latest_debt_state=_DEBT_STATES,
)
def test_row_or_reason_ratio_of_sums_and_per_metric_skips(
    window_stmts: list[StatementRow],
    price: float,
    latest_debt_state: str,
) -> None:
    years = [2025 - i for i in range(len(window_stmts))]
    statements = dict(zip(years, window_stmts, strict=True))
    statements[years[0]]["debt_state"] = latest_debt_state

    row = _screen_row(years, statements, price=price)
    assert row["years"] == len(years)
    assert row["debt_state"] == latest_debt_state

    oe_ps_values: list[float] = []
    ni_values: list[float] = []
    rev_values: list[float] = []
    debt_values: list[float] = []
    equity_values: list[float] = []
    for y in years:
        stmt = statements[y]
        oe = stmt.get("owner_earnings")
        shares = stmt.get("shares")
        if oe is not None and shares is not None and shares != 0:
            oe_ps_values.append(oe / shares)
        if (ni := stmt.get("net_income")) is not None:
            ni_values.append(ni)
        if (rev := stmt.get("revenue")) is not None:
            rev_values.append(rev)
        if (debt := stmt.get("debt")) is not None:
            debt_values.append(debt)
        if (eq := stmt.get("equity")) is not None:
            equity_values.append(eq)

    raw_oe_ps = sum(oe_ps_values) / len(oe_ps_values) if oe_ps_values else None
    if raw_oe_ps is None or raw_oe_ps / price > 1.0 or raw_oe_ps / price < -1.0:
        assert row["oe_per_share"] is None
        assert row["oe_yield"] is None
        assert row["payback_years"] is None
        assert row["oe_note"] is not None
    else:
        _assert_close_or_both_none(row["oe_per_share"], raw_oe_ps)
        _assert_close_or_both_none(row["oe_yield"], raw_oe_ps / price)
        assert row["oe_note"] is None
        if raw_oe_ps > 0:
            _assert_close_or_both_none(row["payback_years"], price / raw_oe_ps)
        else:
            assert row["payback_years"] is None

    rev_sum = _seq_sum(rev_values) if rev_values else None
    expected_margin = (
        _seq_sum(ni_values) / rev_sum
        if ni_values and rev_sum is not None and rev_sum > 0
        else None
    )
    _assert_close_or_both_none(row["ni_margin"], expected_margin)

    if latest_debt_state in ("unknown", "n/a"):
        assert row["debt_to_equity"] is None
        assert row["no_debt"] is None
    elif latest_debt_state == "zero":
        assert row["debt_to_equity"] == 0.0
        assert row["no_debt"] is True
    else:
        assert row["no_debt"] is False
        eq_sum = _seq_sum(equity_values) if equity_values else None
        expected_de = (
            _seq_sum(debt_values) / eq_sum
            if debt_values and eq_sum is not None and eq_sum > 0
            else None
        )
        _assert_close_or_both_none(row["debt_to_equity"], expected_de)


@settings(deadline=None, max_examples=100)
@given(
    other_revs=st.lists(_SCREEN_AMOUNT, min_size=0, max_size=4),
    other_equities=st.lists(_SCREEN_AMOUNT, min_size=0, max_size=4),
    rev_deficit=st.floats(min_value=0.0, max_value=1e6, allow_nan=False, allow_infinity=False),
    eq_deficit=st.floats(min_value=0.0, max_value=1e6, allow_nan=False, allow_infinity=False),
    ni_val=_SCREEN_POS_AMOUNT,
    debt_val=_SCREEN_POS_AMOUNT,
    price=_POSITIVE_PRICE,
)
def test_row_or_reason_non_positive_denominators_and_unknown_debt(
    other_revs: list[float],
    other_equities: list[float],
    rev_deficit: float,
    eq_deficit: float,
    ni_val: float,
    debt_val: float,
    price: float,
) -> None:
    n_years = max(len(other_revs), len(other_equities)) + 1
    years = [2025 - i for i in range(n_years)]

    latest_rev = _non_positive_lead(other_revs, rev_deficit)
    latest_eq = _non_positive_lead(other_equities, eq_deficit)

    statements: dict[int, StatementRow] = {}
    for idx, year in enumerate(years):
        statements[year] = {
            "owner_earnings": 10.0,
            "shares": 10.0,
            "net_income": ni_val,
            "revenue": latest_rev if idx == 0 else (other_revs[idx - 1] if idx - 1 < len(other_revs) else None),
            "debt": debt_val,
            "equity": latest_eq if idx == 0 else (other_equities[idx - 1] if idx - 1 < len(other_equities) else None),
            "debt_state": "positive",
        }

    row = _screen_row(years, statements, price=price)
    assert row["ni_margin"] is None
    assert row["debt_to_equity"] is None
    assert row["no_debt"] is False

    unknown_statements = copy.deepcopy(statements)
    for idx, year in enumerate(years):
        unknown_statements[year]["equity"] = abs(latest_eq) + 10.0 if idx == 0 else 10.0
        unknown_statements[year]["debt_state"] = "unknown"
        if idx == 0:
            unknown_statements[year]["debt"] = None
    unknown_row = _screen_row(years, unknown_statements, price=price)
    assert unknown_row["debt_state"] == "unknown"
    assert unknown_row["debt_to_equity"] is None
    assert unknown_row["no_debt"] is None


@settings(deadline=None, max_examples=100)
@given(
    mode=st.sampled_from(["free", "tie", "missing_latest"]),
    n_years_free=st.integers(min_value=1, max_value=5),
    tie_years=st.sampled_from([1, 2, 4]),
    oes=st.lists(_SCREEN_POS_AMOUNT, min_size=5, max_size=5),
    shares_list=st.lists(_SCREEN_SHARES, min_size=5, max_size=5),
    nis=st.lists(_SCREEN_AMOUNT, min_size=5, max_size=5),
    revs=st.lists(_SCREEN_POS_AMOUNT, min_size=5, max_size=5),
    price_pad=st.floats(min_value=0.0, max_value=1e4, allow_nan=False, allow_infinity=False),
)
def test_row_or_reason_conservative_selection_and_ties(
    mode: str,
    n_years_free: int,
    tie_years: int,
    oes: list[float],
    shares_list: list[float],
    nis: list[float],
    revs: list[float],
    price_pad: float,
) -> None:
    if mode == "tie":
        n_years = tie_years
    elif mode == "missing_latest":
        n_years = max(2, n_years_free)
    else:
        n_years = n_years_free

    years = [2025 - i for i in range(n_years)]
    statements: dict[int, StatementRow] = {}
    for idx, year in enumerate(years):
        src = 0 if mode == "tie" else idx
        if mode == "missing_latest" and idx == 0:
            statements[year] = {
                "owner_earnings": oes[0],
                "shares": None,
                "net_income": None,
                "revenue": revs[0],
                "debt": 1.0,
                "equity": 10.0,
                "debt_state": "positive",
            }
        else:
            statements[year] = {
                "owner_earnings": oes[src],
                "shares": shares_list[src],
                "net_income": nis[src],
                "revenue": revs[src],
                "debt": 1.0,
                "equity": 10.0,
                "debt_state": "positive",
            }

    oe_ps_present = [
        oe / sh
        for y in years
        if (oe := statements[y].get("owner_earnings")) is not None
        and (sh := statements[y].get("shares")) is not None
    ]
    max_oe_ps = max(oe_ps_present)
    price = max(1.0, max_oe_ps * 2.0) + price_pad
    row = _screen_row(years, statements, price=price)

    avg_label = f"{n_years}y avg"
    mean_oe = sum(oe_ps_present) / len(oe_ps_present)
    avg_yield = mean_oe / price
    latest_stmt = statements[years[0]]
    latest_oe_raw = latest_stmt.get("owner_earnings")
    latest_shares = latest_stmt.get("shares")
    latest_oe = (
        latest_oe_raw / latest_shares
        if latest_oe_raw is not None and latest_shares is not None
        else None
    )
    latest_yield = latest_oe / price if latest_oe is not None else None

    if latest_yield is None:
        assert row["oe_yield_latest"] is None
        assert row["oe_yield_cons"] == row["oe_yield"]
        assert row["oe_yield_basis"] == avg_label
    elif latest_yield == avg_yield:
        assert (row["oe_yield_cons"], row["oe_yield_basis"]) == (row["oe_yield"], avg_label)
    else:
        expected_yield_cons = min(latest_yield, avg_yield)
        expected_yield_basis = "latest" if expected_yield_cons == latest_yield else avg_label
        _assert_close_or_both_none(row["oe_yield_cons"], expected_yield_cons)
        assert row["oe_yield_basis"] == expected_yield_basis

    ni_present = [ni for y in years if (ni := statements[y].get("net_income")) is not None]
    rev_present = [rev for y in years if (rev := statements[y].get("revenue")) is not None]
    avg_margin = sum(ni_present) / sum(rev_present)
    latest_ni = latest_stmt.get("net_income")
    latest_rev = latest_stmt.get("revenue")
    latest_margin = (
        latest_ni / latest_rev
        if latest_ni is not None and latest_rev is not None
        else None
    )
    if latest_margin is None:
        assert row["ni_margin_latest"] is None
        assert row["ni_margin_cons"] == row["ni_margin"]
        assert row["ni_margin_basis"] == avg_label
    elif latest_margin == avg_margin:
        assert (row["ni_margin_cons"], row["ni_margin_basis"]) == (row["ni_margin"], avg_label)
    else:
        expected_margin_cons = min(latest_margin, avg_margin)
        expected_margin_basis = "latest" if expected_margin_cons == latest_margin else avg_label
        _assert_close_or_both_none(row["ni_margin_cons"], expected_margin_cons)
        assert row["ni_margin_basis"] == expected_margin_basis

    avg_payback = price / mean_oe
    if latest_oe is None:
        assert row["payback_cons"] == row["payback_years"]
        assert row["payback_basis"] == avg_label
    else:
        latest_payback = price / latest_oe
        if latest_payback == avg_payback:
            assert (row["payback_cons"], row["payback_basis"]) == (row["payback_years"], avg_label)
        else:
            expected_pb_cons = max(latest_payback, avg_payback)
            expected_pb_basis = "latest" if expected_pb_cons == latest_payback else avg_label
            _assert_close_or_both_none(row["payback_cons"], expected_pb_cons)
            assert row["payback_basis"] == expected_pb_basis


@settings(deadline=None, max_examples=100)
@given(
    price=_POSITIVE_PRICE,
    shares=_SCREEN_SHARES,
    ratio=st.floats(min_value=1.05, max_value=1.95, allow_nan=False, allow_infinity=False),
    sign=st.sampled_from([1.0, -1.0]),
    extra_years=st.integers(min_value=0, max_value=4),
    both_exceed=st.booleans(),
)
def test_row_or_reason_scale_guard_nulls_yields(
    price: float,
    shares: float,
    ratio: float,
    sign: float,
    extra_years: int,
    both_exceed: bool,
) -> None:
    years = [2025 - i for i in range(1 + extra_years)]
    latest_oe_ps = sign * ratio * price
    statements: dict[int, StatementRow] = {}
    for idx, year in enumerate(years):
        oe = latest_oe_ps * shares if (idx == 0 or both_exceed) else 0.0
        statements[year] = {
            "owner_earnings": oe,
            "shares": shares,
            "net_income": 1.0,
            "revenue": 10.0,
            "debt": 1.0,
            "equity": 10.0,
            "debt_state": "positive",
        }

    row = _screen_row(years, statements, price=price)
    assert row["oe_yield_latest"] is None

    if both_exceed or extra_years == 0:
        assert row["oe_yield"] is None
        assert row["oe_per_share"] is None
        assert row["oe_note"] == screen.OE_NOTE_SCALE
        assert row["oe_yield_cons"] is None
        assert row["oe_yield_basis"] is None
        assert row["payback_years"] is None
    else:
        assert row["oe_yield"] is not None
        assert row["oe_yield_cons"] == row["oe_yield"]
        assert row["oe_yield_basis"] == f"{len(years)}y avg"


@settings(deadline=None, max_examples=100)
@given(
    latest_mag=st.floats(min_value=0.0, max_value=1e4, allow_nan=False, allow_infinity=False),
    older_mag=_SCREEN_POS_AMOUNT,
    shares=_SCREEN_SHARES,
    price_pad=st.floats(min_value=0.0, max_value=1e4, allow_nan=False, allow_infinity=False),
    non_positive_latest=st.booleans(),
)
def test_row_or_reason_non_positive_oe_nulls_payback_cons(
    latest_mag: float,
    older_mag: float,
    shares: float,
    price_pad: float,
    non_positive_latest: bool,
) -> None:
    years = [2025, 2024]
    if non_positive_latest:
        latest_oe_ps = -latest_mag
        older_oe_ps = latest_mag + older_mag + 1.0
    else:
        latest_oe_ps = latest_mag + 1.0
        older_oe_ps = -(latest_oe_ps + older_mag)

    price = max(1.0, abs(latest_oe_ps), abs(older_oe_ps)) * 2.0 + price_pad
    statements: dict[int, StatementRow] = {
        2025: {
            "owner_earnings": latest_oe_ps * shares,
            "shares": shares,
            "net_income": 5.0,
            "revenue": 50.0,
            "debt": 1.0,
            "equity": 10.0,
            "debt_state": "positive",
        },
        2024: {
            "owner_earnings": older_oe_ps * shares,
            "shares": shares,
            "net_income": 5.0,
            "revenue": 50.0,
            "debt": 1.0,
            "equity": 10.0,
            "debt_state": "positive",
        },
    }
    row = _screen_row(years, statements, price=price)
    assert row["oe_note"] is None
    assert row["payback_cons"] is None
    assert row["payback_basis"] is None

    if non_positive_latest:
        assert row["payback_years"] is not None
        assert row["oe_yield_latest"] is not None
        assert row["oe_yield_latest"] <= 0.0
        assert row["oe_yield_cons"] == row["oe_yield_latest"]
        assert row["oe_yield_basis"] == "latest"
    else:
        assert row["payback_years"] is None


@settings(deadline=None, max_examples=100)
@given(
    friday_date=st.dates(min_value=date(2020, 1, 3), max_value=date(2030, 12, 27)).filter(
        lambda d: d.weekday() == 4
    ),
    build_offset_sec=st.integers(min_value=0, max_value=2 * 3600 - 1),
    weekend_offset_sec=st.integers(min_value=2 * 3600, max_value=50 * 3600 - 1),
    monday_grace_offset_sec=st.integers(min_value=50 * 3600, max_value=84 * 3600),
    post_grace_offset_sec=st.integers(min_value=84 * 3600 + 1, max_value=168 * 3600 - 1),
)
def test_serve_weekend_and_monday_grace_stay_fresh(
    friday_date: date,
    build_offset_sec: int,
    weekend_offset_sec: int,
    monday_grace_offset_sec: int,
    post_grace_offset_sec: int,
) -> None:
    friday_run = datetime(
        friday_date.year,
        friday_date.month,
        friday_date.day,
        22,
        0,
        0,
        tzinfo=UTC,
    )
    built_at = friday_run + timedelta(seconds=build_offset_sec)
    assert not _served_stale(built_at, friday_run + timedelta(seconds=weekend_offset_sec))
    assert not _served_stale(built_at, friday_run + timedelta(seconds=monday_grace_offset_sec))
    assert _served_stale(built_at, friday_run + timedelta(seconds=post_grace_offset_sec))


@settings(deadline=None, max_examples=100)
@given(
    built_at=_UTC_DATETIMES,
    now=_UTC_DATETIMES,
)
def test_serve_stale_schedule_utc_cutoff(
    built_at: datetime,
    now: datetime,
) -> None:
    expected_stale = built_at < _expected_stale_cutoff(now)
    assert _served_stale(built_at, now) is expected_stale


_SCREEN_INDEX_IDS = sp1500_map.INDEX_IDS
_SCREEN_UNIVERSES = sp1500_map.VALID_UNIVERSES
_SCREEN_TICKER_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_SCREEN_YIELD = st.one_of(
    st.none(),
    st.just(0.0),
    st.just(-0.0),
    st.floats(min_value=-10.0, max_value=10.0, allow_nan=False, allow_infinity=False),
)
_SCREEN_SECTOR_VAL = st.one_of(
    st.none(),
    st.floats(min_value=-100.0, max_value=100.0, allow_nan=False, allow_infinity=False),
)


def _assert_ranked_rows(ranked: list[dict[str, Any]]) -> None:
    known = [r for r in ranked if r.get("oe_yield") is not None]
    blank = [r for r in ranked if r.get("oe_yield") is None]
    assert ranked == known + blank
    for prev, curr in itertools.pairwise(known):
        assert float(prev["oe_yield"]) >= float(curr["oe_yield"])
    assert [str(r.get("ticker")) for r in blank] == sorted(
        str(r.get("ticker")) for r in blank
    )


def _resolved_screen_index(
    entry: dict[str, Any],
    constituents: dict[str, sp1500_map.Constituent],
) -> sp1500_map.IndexId | None:
    raw = entry.get("index")
    if raw in _SCREEN_INDEX_IDS:
        return raw
    hit = sp1500_map.lookup_constituent(str(entry.get("ticker") or ""), constituents)
    return hit.index if hit is not None else None


@st.composite
def _rank_row_list(draw: st.DrawFn) -> list[dict[str, Any]]:
    count = draw(st.integers(min_value=0, max_value=25))
    rows: list[dict[str, Any]] = []
    for _ in range(count):
        row: dict[str, Any] = {
            "ticker": draw(st.text(alphabet=_SCREEN_TICKER_CHARS, min_size=1, max_size=5)),
        }
        if draw(st.booleans()):
            row["oe_yield"] = draw(_SCREEN_YIELD)
        rows.append(row)
    return rows


@settings(deadline=None, max_examples=100)
@example(
    [
        {"ticker": "B", "oe_yield": 0.1},
        {"ticker": "A", "oe_yield": 0.5},
        {"ticker": "C", "oe_yield": None},
    ]
)
@given(rows=_rank_row_list())
def test_rank_rows_preserves_count_orders_yields_and_puts_none_last(
    rows: list[dict[str, Any]],
) -> None:
    ranked = screen.rank_rows(rows)
    assert len(ranked) == len(rows)
    assert sorted(id(r) for r in ranked) == sorted(id(r) for r in rows)
    _assert_ranked_rows(ranked)


@st.composite
def _slice_payload_case(
    draw: st.DrawFn,
) -> tuple[dict[str, Any], dict[str, sp1500_map.Constituent], sp1500_map.UniverseId]:
    target = draw(st.sampled_from(_SCREEN_UNIVERSES))
    constituent_tickers = draw(
        st.lists(
            st.text(alphabet=_SCREEN_TICKER_CHARS, min_size=1, max_size=5),
            min_size=0,
            max_size=8,
            unique=True,
        )
    )
    constituents: dict[str, sp1500_map.Constituent] = {}
    for ticker in constituent_tickers:
        constituents[ticker] = sp1500_map.Constituent(
            ticker=ticker,
            index=draw(st.sampled_from(_SCREEN_INDEX_IDS)),
            sector="Technology",
            sub_industry=None,
        )
    unknown_tickers = draw(
        st.lists(
            st.text(alphabet=_SCREEN_TICKER_CHARS, min_size=1, max_size=5).filter(
                lambda t: t not in constituents
            ),
            min_size=0,
            max_size=4,
            unique=True,
        )
    )
    ticker_pool = constituent_tickers + unknown_tickers

    def draw_index_field(entry: dict[str, Any]) -> None:
        index_mode = draw(st.sampled_from(["explicit", "none", "omit"]))
        if index_mode == "explicit":
            entry["index"] = draw(st.sampled_from(_SCREEN_INDEX_IDS))
        elif index_mode == "none":
            entry["index"] = None

    row_count = 0 if not ticker_pool else draw(st.integers(min_value=0, max_value=15))
    rows: list[dict[str, Any]] = []
    sic_names: dict[str, str] = {}
    for _ in range(row_count):
        row: dict[str, Any] = {
            "ticker": draw(st.sampled_from(ticker_pool)),
            "oe_yield": draw(_SCREEN_YIELD),
            "debt_state": draw(_DEBT_STATES),
            "payback_years": draw(_SCREEN_SECTOR_VAL),
            "ni_margin": draw(_SCREEN_SECTOR_VAL),
            "debt_to_equity": draw(_SCREEN_SECTOR_VAL),
            "no_debt": draw(st.one_of(st.none(), st.booleans())),
        }
        draw_index_field(row)
        if draw(st.booleans()):
            row["price_as_of"] = draw(
                st.one_of(
                    st.none(),
                    st.dates(min_value=date(2025, 1, 1), max_value=date(2026, 12, 31)).map(
                        date.isoformat
                    ),
                )
            )
        if draw(st.booleans()):
            sic = draw(st.integers(min_value=100, max_value=9999))
            row["sic"] = sic
            sic_names[str(sic)] = f"SIC {sic}"
        rows.append(row)

    excluded_count = 0 if not ticker_pool else draw(st.integers(min_value=0, max_value=10))
    excluded: list[dict[str, Any]] = []
    for _ in range(excluded_count):
        entry: dict[str, Any] = {
            "ticker": draw(st.sampled_from(ticker_pool)),
            "reason": "no facts",
        }
        draw_index_field(entry)
        excluded.append(entry)

    payload: dict[str, Any] = {
        "universe": "sp1500",
        "built_at": "2026-11-23T22:00:00+00:00",
        "stale": False,
        "error": None,
        "rows": rows,
        "excluded": excluded,
        "meta": {"debt_coverage": {}, "column_coverage": {}, "custom": "kept"},
    }
    if sic_names:
        payload["sic_names"] = {**sic_names, "99999": "Unused"}
    return payload, constituents, target


@settings(deadline=None, max_examples=100)
@given(case=_slice_payload_case())
def test_slice_payload_does_not_mutate_and_preserves_metadata_invariants(
    case: tuple[dict[str, Any], dict[str, sp1500_map.Constituent], sp1500_map.UniverseId],
) -> None:
    payload, constituents, target = case
    original = copy.deepcopy(payload)
    allowed: set[sp1500_map.IndexId] = (
        set(_SCREEN_INDEX_IDS) if target == "sp1500" else {target}
    )

    with patch("app.screen.load_constituents", return_value=constituents):
        sliced = screen.slice_payload(payload, target)

    assert payload == original
    assert sliced["universe"] == target

    rows = sliced["rows"]
    excluded = sliced["excluded"]
    assert sliced["count"] == len(rows)
    assert sliced["ranked"] == sum(1 for r in rows if r.get("oe_yield") is not None)
    assert sliced["skipped"] == len(excluded)
    assert sliced["count"] == sliced["ranked"] + sum(
        1 for r in rows if r.get("oe_yield") is None
    )
    assert sliced["meta"]["custom"] == "kept"
    assert sliced["meta"]["debt_coverage"] == screen.debt_coverage(rows)
    assert sliced["meta"]["column_coverage"] == screen.column_coverage(rows)

    expected_rows = [
        r for r in payload["rows"] if _resolved_screen_index(r, constituents) in allowed
    ]
    expected_excluded = [
        e for e in payload["excluded"] if _resolved_screen_index(e, constituents) in allowed
    ]
    assert sorted(r["ticker"] for r in rows) == sorted(r["ticker"] for r in expected_rows)
    assert sorted(e["ticker"] for e in excluded) == sorted(
        e["ticker"] for e in expected_excluded
    )
    assert all(r["index"] in allowed for r in rows)
    assert all(e["index"] in allowed for e in excluded)
    _assert_ranked_rows(rows)

    price_dates = [str(r["price_as_of"]) for r in rows if r.get("price_as_of")]
    assert sliced["price_as_of"] == (max(price_dates) if price_dates else None)
    if "sic_names" in payload:
        present_sics = {str(r["sic"]) for r in rows if r.get("sic") is not None}
        assert set(sliced["sic_names"]) <= present_sics


_SIC_DIVISION_RANGES: tuple[tuple[int, int, str], ...] = (
    (1, 9, "Agriculture, Forestry & Fishing"),
    (10, 14, "Mining"),
    (15, 17, "Construction"),
    (20, 39, "Manufacturing"),
    (40, 49, "Transportation, Communications & Utilities"),
    (50, 51, "Wholesale Trade"),
    (52, 59, "Retail Trade"),
    (60, 67, "Finance, Insurance & Real Estate"),
    (70, 89, "Services"),
    (91, 99, "Public Administration"),
)

_EXPECTED_SIC_BY_CODE: dict[int, str] = {
    code: name
    for lo, hi, name in _SIC_DIVISION_RANGES
    for major in range(lo, hi + 1)
    for code in (major, *range(major * 100, major * 100 + 100))
}

_SHARE_CLASS_COUNT = st.floats(
    min_value=1.0,
    max_value=1e11,
    allow_nan=False,
    allow_infinity=False,
)
_SHARE_CLASS_RATIO = st.floats(
    min_value=1e-4,
    max_value=1e4,
    allow_nan=False,
    allow_infinity=False,
)
_EPS_VALUE = st.floats(
    min_value=1e-2,
    max_value=1e4,
    allow_nan=False,
    allow_infinity=False,
)


@settings(deadline=None, max_examples=250)
@given(code=st.integers(min_value=0, max_value=9999))
@example(0)
@example(100)
@example(1800)
@example(6800)
@example(9000)
@example(9995)
def test_sic_division_valid_domain_mapping(code: int) -> None:
    expected = _EXPECTED_SIC_BY_CODE.get(code)
    assert sic_division(code) == expected
    assert sic_division(f" {code} ") == expected


@settings(deadline=None, max_examples=100)
@given(
    division=st.sampled_from(_SIC_DIVISION_RANGES),
    data=st.data(),
    four_digit=st.booleans(),
    suffix=st.integers(min_value=0, max_value=99),
)
def test_sic_division_covers_each_division_short_and_four_digit(
    division: tuple[int, int, str],
    data: st.DataObject,
    four_digit: bool,
    suffix: int,
) -> None:
    lo, hi, name = division
    major = data.draw(st.integers(min_value=lo, max_value=hi))
    code = major * 100 + suffix if four_digit else major
    assert sic_division(code) == name


@settings(deadline=None, max_examples=100)
@given(
    bad=st.one_of(
        st.none(),
        st.integers(max_value=-1),
        st.integers(min_value=10_000),
        st.just(0),
        st.integers(min_value=18, max_value=19),
        st.integers(min_value=68, max_value=69),
        st.just(90),
        st.integers(min_value=1800, max_value=1999),
        st.integers(min_value=6800, max_value=6999),
        st.integers(min_value=9000, max_value=9099),
    )
)
@example(None)
@example(-1)
@example(1800)
@example(10_000)
def test_sic_division_negative_out_of_range_and_unmapped_return_none(
    bad: int | None,
) -> None:
    assert sic_division(bad) is None


@settings(deadline=None, max_examples=100)
@given(
    traded_count=st.one_of(st.none(), _SHARE_CLASS_COUNT),
    other_specs=st.dictionaries(
        st.sampled_from(["x:A", "x:C", "x:D"]),
        st.tuples(_SHARE_CLASS_COUNT, _SHARE_CLASS_RATIO),
        min_size=1,
        max_size=3,
    ),
    scale=_POSITIVE_SCALE,
)
def test_equivalent_shares_cover_counts_scale_linearly_by_ratio(
    traded_count: float | None,
    other_specs: dict[str, tuple[float, float]],
    scale: float,
) -> None:
    entry: dict[str, Any] = {
        "traded_class": "x:B",
        "ratios": {cls: {"ratio": ratio} for cls, (_, ratio) in other_specs.items()},
    }
    cover: dict[str, float] = {cls: count for cls, (count, _) in other_specs.items()}
    if traded_count is not None:
        cover["x:B"] = traded_count

    shares, how = share_classes.equivalent_shares(entry, {"cover": cover})
    expected = (traded_count or 0.0) + sum(
        count * ratio for count, ratio in other_specs.values()
    )
    assert shares is not None
    assert math.isclose(shares, expected, rel_tol=1e-9, abs_tol=1e-9)
    assert "cover" in how

    scaled_shares, scaled_how = share_classes.equivalent_shares(
        entry,
        {"cover": {cls: count * scale for cls, count in cover.items()}},
    )
    assert scaled_shares is not None
    assert math.isclose(scaled_shares, shares * scale, rel_tol=1e-9, abs_tol=1e-9)
    assert "cover" in scaled_how


@settings(deadline=None, max_examples=100)
@given(
    traded_count=_SHARE_CLASS_COUNT,
    other_count=_SHARE_CLASS_COUNT,
    unknown_cls=st.sampled_from(["x:Y", "x:Z"]),
    reason_text=st.text(
        alphabet=st.characters(
            whitelist_categories=("L", "N", "Zs"),
            min_codepoint=32,
            max_codepoint=126,
        ),
        min_size=1,
        max_size=40,
    ).filter(lambda s: s.strip() != ""),
    use_diluted=st.booleans(),
    diluted_mode=st.sampled_from([False, "auto"]),
)
def test_equivalent_shares_unknown_or_null_ratio_returns_none_with_reason(
    traded_count: float,
    other_count: float,
    unknown_cls: str,
    reason_text: str,
    use_diluted: bool,
    diluted_mode: bool | str,
) -> None:
    def _filing(other_cls: str) -> dict[str, Any]:
        cover = {"x:B": traded_count, other_cls: other_count}
        if use_diluted:
            return {
                "cover": cover,
                "diluted": {"x:B": traded_count},
                "basic": {"x:B": traded_count, other_cls: other_count},
            }
        return {"cover": cover}

    unknown_entry: dict[str, Any] = {
        "traded_class": "x:B",
        "ratios": {"x:A": {"ratio": 1500}},
        "diluted_includes_other_classes": diluted_mode,
    }
    shares_unknown, how_unknown = share_classes.equivalent_shares(
        unknown_entry, _filing(unknown_cls)
    )
    assert shares_unknown is None
    assert unknown_cls in how_unknown

    null_entry: dict[str, Any] = {
        "traded_class": "x:B",
        "ratios": {"x:C": {"ratio": None, "reason": reason_text}},
        "diluted_includes_other_classes": diluted_mode,
    }
    shares_null, how_null = share_classes.equivalent_shares(null_entry, _filing("x:C"))
    assert shares_null is None
    assert "x:C" in how_null
    assert reason_text in how_null


@settings(deadline=None, max_examples=100)
@given(
    traded_count=_SHARE_CLASS_COUNT,
    other_count=_SHARE_CLASS_COUNT,
    eps_traded=_EPS_VALUE,
    eps_other=_EPS_VALUE,
    use_diluted=st.booleans(),
)
def test_equivalent_shares_eps_basic_ratio_scales_by_eps(
    traded_count: float,
    other_count: float,
    eps_traded: float,
    eps_other: float,
    use_diluted: bool,
) -> None:
    entry: dict[str, Any] = {
        "traded_class": "x:A",
        "ratios": {"x:C": {"ratio": "eps_basic_ratio"}},
        "diluted_includes_other_classes": False,
    }
    filing: dict[str, Any] = {
        "eps_basic": {"x:A": eps_traded, "x:C": eps_other},
    }
    if use_diluted:
        filing["diluted"] = {"x:A": traded_count}
        filing["basic"] = {"x:A": traded_count, "x:C": other_count}
    else:
        filing["cover"] = {"x:A": traded_count, "x:C": other_count}

    shares, how = share_classes.equivalent_shares(entry, filing)
    expected = traded_count + other_count * (eps_other / eps_traded)
    assert shares is not None
    assert math.isclose(shares, expected, rel_tol=1e-9, abs_tol=1e-9)
    assert ("diluted" if use_diluted else "cover") in how

    zero_eps_filing = {**filing, "eps_basic": {"x:A": 0.0, "x:C": eps_other}}
    missing_shares, missing_how = share_classes.equivalent_shares(entry, zero_eps_filing)
    assert missing_shares is None
    assert "x:C" in missing_how


@settings(deadline=None, max_examples=100)
@given(
    basic_traded=_SHARE_CLASS_COUNT,
    other_specs=st.dictionaries(
        st.sampled_from(["x:B", "x:C"]),
        st.tuples(_SHARE_CLASS_COUNT, _SHARE_CLASS_RATIO),
        min_size=1,
        max_size=2,
    ),
    as_converted=st.booleans(),
    extra_frac=st.floats(
        min_value=0.0, max_value=2.0, allow_nan=False, allow_infinity=False
    ),
    gap_frac=st.floats(
        min_value=0.0, max_value=0.95, allow_nan=False, allow_infinity=False
    ),
)
def test_equivalent_shares_auto_mode_as_converted_vs_sum(
    basic_traded: float,
    other_specs: dict[str, tuple[float, float]],
    as_converted: bool,
    extra_frac: float,
    gap_frac: float,
) -> None:
    entry: dict[str, Any] = {
        "traded_class": "x:A",
        "ratios": {cls: {"ratio": ratio} for cls, (_, ratio) in other_specs.items()},
        "diluted_includes_other_classes": "auto",
    }
    converted = sum(count * ratio for count, ratio in other_specs.values())
    total_basic = basic_traded + converted
    if as_converted:
        diluted_traded = total_basic * (1.0 + extra_frac)
        assume(diluted_traded >= total_basic)
        expected = diluted_traded
    else:
        diluted_traded = basic_traded + converted * gap_frac
        assume(diluted_traded < total_basic)
        expected = diluted_traded + converted

    basic_counts = {"x:A": basic_traded, **{cls: count for cls, (count, _) in other_specs.items()}}
    filing: dict[str, Any] = {
        "diluted": {"x:A": diluted_traded},
        "basic": basic_counts,
    }
    shares, how = share_classes.equivalent_shares(entry, filing)
    assert shares is not None
    assert math.isclose(shares, expected, rel_tol=1e-9, abs_tol=1e-9)
    assert "diluted" in how


def _fy_duration_fact(
    start: date,
    end: date,
    fy: int,
    accn: str,
    filed: date,
    val: float,
    *,
    fp: str = "FY",
    form: str = "10-K",
) -> dict[str, Any]:
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "val": val,
        "fy": fy,
        "fp": fp,
        "form": form,
        "filed": filed.isoformat(),
        "accn": accn,
    }


@settings(deadline=None, max_examples=100)
@given(
    filings=st.lists(
        st.tuples(
            st.dates(min_value=date(2015, 1, 1), max_value=date(2028, 12, 31)),
            st.integers(min_value=300, max_value=380),
            st.integers(min_value=0, max_value=120),
            st.integers(min_value=0, max_value=2),
            _FINITE_AMOUNT,
        ),
        min_size=1,
        max_size=4,
    ),
)
def test_normalize_fiscal_years_consistent_filer_returns_identity(
    filings: list[tuple[date, int, int, int, float]],
) -> None:
    entries: list[dict[str, Any]] = []
    for idx, (end, dur, filed_lag, num_comp, val) in enumerate(filings):
        accn = f"a{idx}"
        fy = fiscal_year_label(end)
        filed = end + timedelta(days=filed_lag)
        entries.append(
            _fy_duration_fact(end - timedelta(days=dur), end, fy, accn, filed, val)
        )
        for comp in range(1, num_comp + 1):
            comp_end = end - timedelta(days=365 * comp)
            entries.append(
                _fy_duration_fact(
                    comp_end - timedelta(days=dur),
                    comp_end,
                    fy,
                    accn,
                    filed,
                    val,
                )
            )
    payload = _companyfacts(Revenues=entries)
    assert normalize_fiscal_years(payload) is payload


@settings(deadline=None, max_examples=100)
@given(
    end1=st.dates(min_value=date(2015, 1, 1), max_value=date(2028, 12, 31)),
    gap_days=st.integers(min_value=350, max_value=380),
    dur0=st.integers(min_value=350, max_value=380),
    dur1=st.integers(min_value=350, max_value=380),
    filed_lag0=st.integers(min_value=0, max_value=120),
    filed_lag1=st.integers(min_value=0, max_value=120),
    wrong_delta=st.integers(min_value=-3, max_value=3).filter(lambda d: d != 0),
    include_comparative=st.booleans(),
    val0=_FINITE_AMOUNT,
    val1=_FINITE_AMOUNT,
)
def test_normalize_fiscal_years_rekeys_wrong_fy_by_period_end(
    end1: date,
    gap_days: int,
    dur0: int,
    dur1: int,
    filed_lag0: int,
    filed_lag1: int,
    wrong_delta: int,
    include_comparative: bool,
    val0: float,
    val1: float,
) -> None:
    end0 = end1 - timedelta(days=gap_days)
    y0 = fiscal_year_label(end0)
    y1 = fiscal_year_label(end1)
    assume(y1 > y0)

    wrong_fy = y1 + wrong_delta
    filed0 = end0 + timedelta(days=filed_lag0)
    filed1 = end1 + timedelta(days=filed_lag1)
    entries = [
        _fy_duration_fact(end0 - timedelta(days=dur0), end0, y0, "a1", filed0, val0),
        _fy_duration_fact(end1 - timedelta(days=dur1), end1, wrong_fy, "a2", filed1, val1),
        _fy_duration_fact(
            end1 - timedelta(days=90),
            end1,
            wrong_fy,
            "a2",
            filed1,
            val1,
            fp="Q1",
            form="10-Q",
        ),
    ]
    if include_comparative:
        entries.append(
            _fy_duration_fact(
                end0 - timedelta(days=dur0), end0, wrong_fy, "a2", filed1, val0
            )
        )

    payload = _companyfacts(Revenues=entries)
    original = copy.deepcopy(payload)
    normalized = normalize_fiscal_years(payload)

    assert normalized is not payload
    assert payload == original

    norm_entries = normalized["facts"]["us-gaap"]["Revenues"]["units"]["USD"]
    for entry in norm_entries:
        if entry["fp"] != "FY":
            assert entry["fy"] == wrong_fy
        elif entry["accn"] == "a2":
            assert entry["fy"] == y1
        else:
            assert entry["fy"] == y0

    years, statements = map_companyfacts_to_statements(payload)
    assert years[:2] == [y1, y0]
    assert statements[y1]["revenue"] == val1
    assert statements[y0]["revenue"] == val0


@settings(deadline=None, max_examples=100)
@given(
    valid_end=st.dates(min_value=date(2015, 1, 1), max_value=date(2028, 12, 31)),
    valid_dur=st.integers(min_value=300, max_value=380),
    filed_lag=st.integers(min_value=0, max_value=120),
    stray_after_days=st.integers(min_value=1, max_value=400),
    stray_dur=st.integers(min_value=300, max_value=380),
    stray_fy=st.integers(min_value=2010, max_value=2035),
    stray_first=st.booleans(),
    wrong_delta=st.integers(min_value=-3, max_value=3).filter(lambda d: d != 0),
    val_valid=_FINITE_AMOUNT,
    val_stray=_FINITE_AMOUNT,
)
def test_normalize_fiscal_years_ignores_facts_dated_after_filed(
    valid_end: date,
    valid_dur: int,
    filed_lag: int,
    stray_after_days: int,
    stray_dur: int,
    stray_fy: int,
    stray_first: bool,
    wrong_delta: int,
    val_valid: float,
    val_stray: float,
) -> None:
    filed = valid_end + timedelta(days=filed_lag)
    stray_end = filed + timedelta(days=stray_after_days)
    valid_fy = fiscal_year_label(valid_end)

    valid_fact = _fy_duration_fact(
        valid_end - timedelta(days=valid_dur), valid_end, valid_fy, "a1", filed, val_valid
    )
    stray_fact = _fy_duration_fact(
        stray_end - timedelta(days=stray_dur), stray_end, stray_fy, "a1", filed, val_stray
    )
    entries = [stray_fact, valid_fact] if stray_first else [valid_fact, stray_fact]
    payload = _companyfacts(Revenues=entries)
    assert normalize_fiscal_years(payload) is payload

    miskeyed_fact = {**valid_fact, "fy": valid_fy + wrong_delta}
    miskeyed_entries = (
        [stray_fact, miskeyed_fact] if stray_first else [miskeyed_fact, stray_fact]
    )
    rekeyed = normalize_fiscal_years(_companyfacts(Revenues=miskeyed_entries))
    assert rekeyed["facts"]["us-gaap"]["Revenues"]["units"]["USD"][0]["fy"] == valid_fy
    assert rekeyed["facts"]["us-gaap"]["Revenues"]["units"]["USD"][1]["fy"] == valid_fy


def _assert_cash_year(
    statements: dict[int, StatementRow],
    cash_row: dict[str, Any],
    year: int,
    expected_tag: str,
    expected_val: float,
    share_count: float,
) -> None:
    assert statements[year]["cash"] == expected_val
    assert statements[year]["cash_tag"] == expected_tag
    raw_per_share = cash_row["raw"][str(year)]
    assert raw_per_share is not None
    assert math.isclose(
        raw_per_share, expected_val / share_count, rel_tol=1e-9, abs_tol=1e-9
    )
    cell_text = cash_row["values"][str(year)]
    if expected_tag in LABELED_CASH_TAGS:
        assert "incl. restricted" in cell_text
    else:
        assert "incl. restricted" not in cell_text


@settings(deadline=None, max_examples=100)
@given(
    year_specs=st.dictionaries(
        st.integers(min_value=2015, max_value=2028),
        st.tuples(
            st.lists(
                st.one_of(st.none(), _FINITE_AMOUNT),
                min_size=len(TAG_PREFS["cash"]),
                max_size=len(TAG_PREFS["cash"]),
            ),
            _POSITIVE_SHARES,
            _FINITE_AMOUNT,
        ),
        min_size=1,
        max_size=5,
    ),
)
def test_map_statements_cash_tag_precedence_and_label(
    year_specs: dict[int, tuple[list[float | None], float, float]],
) -> None:
    cash_ladder = TAG_PREFS["cash"]
    us_gaap: dict[str, Any] = {
        "NetIncomeLoss": {
            "units": {
                "USD": [_fy_usd(year, ni) for year, (_, _, ni) in year_specs.items()]
            }
        },
        "WeightedAverageNumberOfDilutedSharesOutstanding": {
            "units": {
                "shares": [
                    {**_fy_usd(year, share_count), "start": f"{year}-01-01"}
                    for year, (_, share_count, _) in year_specs.items()
                ]
            }
        },
    }
    for idx, tag in enumerate(cash_ladder):
        tag_entries = [
            _fy_usd(year, val)
            for year, (cash_vals, _, _) in year_specs.items()
            if (val := cash_vals[idx]) is not None
        ]
        if tag_entries:
            us_gaap[tag] = {"units": {"USD": tag_entries}}

    years, statements = map_companyfacts_to_statements({"facts": {"us-gaap": us_gaap}})
    cash_row = next(
        row for row in build_table(years, statements) if row["metric"] == "Cash per Share"
    )

    for year, (cash_vals, share_count, _) in year_specs.items():
        winner = next(
            (
                (tag, val)
                for tag, val in zip(cash_ladder, cash_vals, strict=True)
                if val is not None
            ),
            None,
        )
        if winner is None:
            assert statements[year]["cash"] is None
            assert statements[year]["cash_tag"] is None
            assert cash_row["values"][str(year)] == "—"
            continue

        expected_tag, expected_val = winner
        _assert_cash_year(
            statements, cash_row, year, expected_tag, expected_val, share_count
        )


@settings(deadline=None, max_examples=100)
@given(
    shared_year=st.integers(min_value=2015, max_value=2027),
    later_gap=st.integers(min_value=1, max_value=3),
    pair_indices=st.integers(min_value=0, max_value=len(TAG_PREFS["cash"]) - 2).flatmap(
        lambda earlier: st.tuples(
            st.just(earlier),
            st.integers(min_value=earlier + 1, max_value=len(TAG_PREFS["cash"]) - 1),
        )
    ),
    earlier_val=_FINITE_AMOUNT,
    later_shared_val=_FINITE_AMOUNT,
    later_only_val=_FINITE_AMOUNT,
    shares=_POSITIVE_SHARES,
    ni=_FINITE_AMOUNT,
)
def test_map_statements_later_cash_tag_fills_only_missing_years(
    shared_year: int,
    later_gap: int,
    pair_indices: tuple[int, int],
    earlier_val: float,
    later_shared_val: float,
    later_only_val: float,
    shares: float,
    ni: float,
) -> None:
    earlier_idx, later_idx = pair_indices
    earlier_tag = TAG_PREFS["cash"][earlier_idx]
    later_tag = TAG_PREFS["cash"][later_idx]
    missing_year = shared_year + later_gap

    us_gaap: dict[str, Any] = {
        earlier_tag: {"units": {"USD": [_fy_usd(shared_year, earlier_val)]}},
        later_tag: {
            "units": {
                "USD": [
                    _fy_usd(shared_year, later_shared_val),
                    _fy_usd(missing_year, later_only_val),
                ]
            }
        },
        "WeightedAverageNumberOfDilutedSharesOutstanding": {
            "units": {
                "shares": [
                    {**_fy_usd(shared_year, shares), "start": f"{shared_year}-01-01"},
                    {**_fy_usd(missing_year, shares), "start": f"{missing_year}-01-01"},
                ]
            }
        },
        "NetIncomeLoss": {
            "units": {
                "USD": [_fy_usd(shared_year, ni), _fy_usd(missing_year, ni)]
            }
        },
    }

    years, statements = map_companyfacts_to_statements({"facts": {"us-gaap": us_gaap}})
    cash_row = next(
        row for row in build_table(years, statements) if row["metric"] == "Cash per Share"
    )
    _assert_cash_year(
        statements, cash_row, shared_year, earlier_tag, earlier_val, shares
    )
    _assert_cash_year(
        statements, cash_row, missing_year, later_tag, later_only_val, shares
    )

    assert (
        RESTRICTED_CASH_TAG in LABELED_CASH_TAGS
        and DISPOSAL_GROUP_CASH_TAG in LABELED_CASH_TAGS
    )


_PEER_REVENUE = st.one_of(
    st.none(),
    st.just(0.0),
    st.just(float(sic_peers.MIN_REVENUE) - 1.0),
    st.just(float(sic_peers.MIN_REVENUE)),
    st.just(float(sic_peers.MIN_REVENUE) + 1.0),
    st.just(100_000_000.0),
    st.just(500_000_000.0),
    st.floats(
        min_value=-1e9,
        max_value=1e12,
        allow_nan=False,
        allow_infinity=False,
    ),
)

_SIC_POOL = tuple(prefix * 10 + digit for prefix in (737, 491) for digit in (0, 1, 2))
_GICS_SECTORS = ("Information Technology", "Financials")
_GICS_SUB_INDUSTRIES = ("Systems Software", "Hardware", "Banks")
_ICB_SECTORS = ("Information Technology", "Financials", "Miscellaneous")
_ICB_INDUSTRIES = ("Software", "Banks", "Specialty")


@st.composite
def _peer_graph(
    draw: st.DrawFn,
) -> tuple[
    dict[str, dict[str, Any]],
    dict[str, us_taxonomy.TaxonomyEntry],
    dict[str, sp1500_map.Constituent],
]:
    tier_mode = draw(st.sampled_from(("mixed", "gics", "icb", "sic")))
    count = draw(st.integers(min_value=0, max_value=24))
    companies: dict[str, dict[str, Any]] = {}
    taxonomy: dict[str, us_taxonomy.TaxonomyEntry] = {}
    constituents: dict[str, sp1500_map.Constituent] = {}

    for idx in range(count):
        cik = str(1000 + idx)
        ticker = f"TK{idx}"
        co: dict[str, Any] = {"t": ticker, "n": f"Company {idx}"}
        rev = draw(_PEER_REVENUE)
        if rev is not None:
            co["r"] = rev
        sic = draw(st.one_of(st.none(), st.sampled_from(_SIC_POOL)))
        if sic is not None:
            co["s"] = sic
        companies[cik] = co

        if tier_mode == "gics" or (tier_mode == "mixed" and draw(st.booleans())):
            constituents[ticker] = sp1500_map.Constituent(
                ticker=ticker,
                index=draw(st.sampled_from(sp1500_map.INDEX_IDS)),
                sector=draw(st.sampled_from(_GICS_SECTORS)),
                sub_industry=draw(
                    st.one_of(st.none(), st.just(""), st.sampled_from(_GICS_SUB_INDUSTRIES))
                ),
            )
        if tier_mode == "icb" or (tier_mode == "mixed" and draw(st.booleans())):
            sector = draw(st.sampled_from(_ICB_SECTORS))
            taxonomy[ticker] = us_taxonomy.TaxonomyEntry(
                ticker=ticker,
                sector=sector,
                industry=draw(st.sampled_from(_ICB_INDUSTRIES)),
                raw_sector=sector,
            )

    return companies, taxonomy, constituents


@settings(deadline=None, max_examples=100)
@given(graph=_peer_graph())
def test_rank_peers_excludes_self_caps_at_max_peers_and_sorts_by_revenue(
    graph: tuple[
        dict[str, dict[str, Any]],
        dict[str, us_taxonomy.TaxonomyEntry],
        dict[str, sp1500_map.Constituent],
    ],
) -> None:
    companies, taxonomy, constituents = graph
    sic_peers.rank_peers(companies, taxonomy=taxonomy, constituents=constituents)

    for cik, co in companies.items():
        peers = co.get("p") or []
        assert cik not in peers
        assert co["t"] not in {companies[peer_cik]["t"] for peer_cik in peers}
        assert len(peers) == len(set(peers))
        assert len(peers) <= sic_peers.MAX_PEERS
        assert all(peer_cik in companies for peer_cik in peers)

        assert all(
            float(companies[peer_cik]["r"]) >= sic_peers.MIN_REVENUE
            for peer_cik in peers
        )
        sort_keys = [
            (-float(companies[peer_cik]["r"]), companies[peer_cik].get("t") or "")
            for peer_cik in peers
        ]
        assert sort_keys == sorted(sort_keys)

        if "p" in co:
            assert co["p"]
            assert co.get("b") in {"gics", "icb", "icb_sector", "sic", "sic3"}
            assert "why" not in co
        else:
            assert isinstance(co.get("why"), str) and co["why"]


_FRAME_CIK = st.one_of(
    st.integers(min_value=1, max_value=8),
    st.integers(min_value=1, max_value=8).map(str),
)
_FRAME_VAL = st.one_of(
    st.just(0.0),
    st.just(100_000.0),
    st.just(500_000.0),
    st.floats(
        min_value=-1e9,
        max_value=1e12,
        allow_nan=False,
        allow_infinity=False,
    ),
    st.none(),
    st.just("bad"),
)


@st.composite
def _revenue_frames(
    draw: st.DrawFn,
) -> dict[int, dict[str, list[dict[str, Any]]]]:
    years = draw(
        st.lists(
            st.integers(min_value=2018, max_value=2026),
            min_size=0,
            max_size=5,
            unique=True,
        )
    )
    frames: dict[int, dict[str, list[dict[str, Any]]]] = {}
    for year in years:
        tags = draw(
            st.lists(
                st.sampled_from(sic_peers.REVENUE_TAGS),
                min_size=0,
                max_size=len(sic_peers.REVENUE_TAGS),
                unique=True,
            )
        )
        end_opt = st.one_of(
            st.just("__OMIT__"),
            st.none(),
            st.just(""),
            st.just(f"{year}-06-30"),
            st.just(f"{year}-12-31"),
        )
        tag_map: dict[str, list[dict[str, Any]]] = {}
        for tag in tags:
            row_count = draw(st.integers(min_value=0, max_value=6))
            rows: list[dict[str, Any]] = []
            for _ in range(row_count):
                kind = draw(st.sampled_from(("normal", "missing_cik", "missing_val", "bad_cik")))
                if kind == "missing_cik":
                    row: dict[str, Any] = {"val": draw(_FRAME_VAL)}
                elif kind == "missing_val":
                    row = {"cik": draw(_FRAME_CIK)}
                elif kind == "bad_cik":
                    row = {"cik": draw(st.sampled_from((None, "not-a-cik"))), "val": draw(_FRAME_VAL)}
                else:
                    row = {"cik": draw(_FRAME_CIK), "val": draw(_FRAME_VAL)}
                end_val = draw(end_opt)
                if end_val != "__OMIT__":
                    row["end"] = end_val
                rows.append(row)
            tag_map[tag] = rows
        frames[year] = tag_map
    return frames


@settings(deadline=None, max_examples=100)
@given(frames=_revenue_frames())
def test_latest_revenue_selects_newest_year_and_max_tag(
    frames: dict[int, dict[str, list[dict[str, Any]]]],
) -> None:
    expected_by_cik: dict[int, list[tuple[int, float, str]]] = {}
    for year, tag_map in frames.items():
        for rows in tag_map.values():
            for row in rows:
                try:
                    cik = int(row["cik"])
                    val = float(row["val"])
                except (KeyError, TypeError, ValueError):
                    continue
                if val > 0:
                    expected_by_cik.setdefault(cik, []).append(
                        (year, val, str(row.get("end") or ""))
                    )

    actual = sic_peers.latest_revenue(frames)
    assert set(actual) == set(expected_by_cik)

    for cik, entries in expected_by_cik.items():
        newest_year = max(year for year, _, _ in entries)
        newest_entries = [(val, end) for year, val, end in entries if year == newest_year]
        max_val = max(val for val, _ in newest_entries)
        valid_ends = {end for val, end in newest_entries if val == max_val}
        rev, year, end = actual[cik]
        assert year == newest_year
        assert rev == max_val
        assert end in valid_ends


_SP1500_TICKERS = ("AAPL", "MSFT", "BRK.B", "COLM", "WAL", "UAA", "PRK", "AAMI")
_SP1500_SECTORS = ("Information Technology", "Financials", "Consumer Discretionary", "Energy")
_SP1500_SUBS = ("", "Systems Software", "Regional Banks", "Apparel")
_BUILD_DATE = st.dates(min_value=date(2000, 1, 1), max_value=date(2035, 12, 31))
_META_VALUE = st.one_of(st.none(), st.booleans(), st.integers(), st.text(max_size=20))


@st.composite
def _sp1500_rows_by_index(
    draw: st.DrawFn,
) -> dict[sp1500_map.IndexId, list[sp1500_map.ConstituentRow]]:
    rows_by_index: dict[sp1500_map.IndexId, list[sp1500_map.ConstituentRow]] = {}
    for index_id in sp1500_map.INDEX_IDS:
        rows_by_index[index_id] = draw(
            st.lists(
                st.builds(
                    sp1500_map.ConstituentRow,
                    ticker=st.sampled_from(_SP1500_TICKERS),
                    name=st.text(max_size=20),
                    sector=st.sampled_from(_SP1500_SECTORS),
                    sub_industry=st.sampled_from(_SP1500_SUBS),
                ),
                min_size=0,
                max_size=6,
            )
        )
    return rows_by_index


@settings(deadline=None, max_examples=100)
@given(
    rows_by_index=_sp1500_rows_by_index(),
    date_a=_BUILD_DATE,
    date_b=_BUILD_DATE,
    note=st.text(max_size=40),
    schema_version=st.integers(min_value=1, max_value=10),
    sources_map=st.dictionaries(
        st.text(min_size=1, max_size=8), st.text(max_size=25), max_size=4
    ),
    extra_meta=st.dictionaries(
        st.text(min_size=1, max_size=12).filter(lambda k: k != "constituents"),
        _META_VALUE,
        max_size=5,
    ),
)
def test_sp1500_map_diff_summary_ignores_metadata_and_date(
    rows_by_index: dict[sp1500_map.IndexId, list[sp1500_map.ConstituentRow]],
    date_a: date,
    date_b: date,
    note: str,
    schema_version: int,
    sources_map: dict[str, str],
    extra_meta: dict[str, Any],
) -> None:
    old, _ = sp1500_map.build_map(rows_by_index, date_a.isoformat())
    new, _ = sp1500_map.build_map(rows_by_index, date_b.isoformat())
    new = {
        **new,
        "note": note,
        "schema_version": schema_version,
        "sources": sources_map,
        **extra_meta,
    }
    assert sp1500_map.diff_summary(old, new) == []


_TAXONOMY_SYMBOLS = ("AAPL", "MSFT", "CRWV", "SOFI", "BRK/B", "o", "  xyz ", "")
_TAXONOMY_SECTORS = (*us_taxonomy.ICB_SECTOR_TO_GICS, "Miscellaneous", "Custom", "")
_TAXONOMY_INDUSTRIES = ("Software", "Banks", "Oil & Gas", "   ", "")


@settings(deadline=None, max_examples=100)
@given(
    rows=st.lists(
        st.fixed_dictionaries(
            {
                "symbol": st.sampled_from(_TAXONOMY_SYMBOLS),
                "sector": st.sampled_from(_TAXONOMY_SECTORS),
                "industry": st.sampled_from(_TAXONOMY_INDUSTRIES),
                "name": st.text(max_size=20),
            }
        ),
        min_size=0,
        max_size=12,
    ),
    date_a=_BUILD_DATE,
    date_b=_BUILD_DATE,
    note=st.text(max_size=40),
    source=st.text(max_size=40),
    schema_version=st.integers(min_value=1, max_value=10),
    sector_map=st.dictionaries(
        st.text(min_size=1, max_size=12), st.text(max_size=20), max_size=5
    ),
    extra_meta=st.dictionaries(
        st.text(min_size=1, max_size=12).filter(lambda k: k != "tickers"),
        _META_VALUE,
        max_size=5,
    ),
)
def test_us_taxonomy_diff_summary_ignores_metadata_and_date(
    rows: list[dict[str, str]],
    date_a: date,
    date_b: date,
    note: str,
    source: str,
    schema_version: int,
    sector_map: dict[str, str],
    extra_meta: dict[str, Any],
) -> None:
    old = us_taxonomy.build_taxonomy(rows, date_a.isoformat(), min_rows=0)
    new = us_taxonomy.build_taxonomy(rows, date_b.isoformat(), min_rows=0)
    new = {
        **new,
        "note": note,
        "source": source,
        "schema_version": schema_version,
        "sector_map": sector_map,
        **extra_meta,
    }
    assert us_taxonomy.diff_summary(old, new) == []


_JSON_SCALAR = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(),
    st.floats(allow_nan=True, allow_infinity=True),
    st.text(max_size=24),
)
_JSON_VALUE: st.SearchStrategy[Any] = st.recursive(
    _JSON_SCALAR,
    lambda children: st.one_of(
        st.lists(children, max_size=4),
        st.dictionaries(st.text(max_size=12), children, max_size=4),
    ),
    max_leaves=20,
)
_SPLIT_FIELD_VALUE = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(),
    st.floats(allow_nan=True, allow_infinity=True),
    st.sampled_from(
        ("", "0", "-1", "2", "1.5", "nan", "inf", "-inf", "1e309", "bad")
    ),
    st.text(max_size=16),
    st.lists(st.integers(), max_size=2),
    st.dictionaries(st.text(max_size=4), st.integers(), max_size=2),
)
_POSITIVE_SPLIT_TERM = st.one_of(
    st.integers(min_value=1, max_value=10**6),
    st.floats(min_value=1e-6, max_value=1e6, allow_nan=False, allow_infinity=False),
)
_SPLIT_TIMESTAMP = st.integers(min_value=-2_208_988_800, max_value=4_102_444_800)


def _assert_valid_yahoo_splits(parsed: list[Split]) -> None:
    for split in parsed:
        assert isinstance(split, Split)
        assert type(split.ex_date) is date
        assert math.isfinite(split.ratio)
        assert split.ratio > 0
    assert [split.ex_date for split in parsed] == sorted(
        split.ex_date for split in parsed
    )


@settings(deadline=None, max_examples=100)
@given(payload=_JSON_VALUE)
def test_parse_yahoo_splits_arbitrary_json_never_raises(payload: Any) -> None:
    parsed = quote._parse_yahoo_splits(payload)
    _assert_valid_yahoo_splits(parsed)


@st.composite
def _yahoo_split_entries(draw: st.DrawFn) -> dict[str, Any]:
    count = draw(st.integers(min_value=0, max_value=10))
    raw_splits: dict[str, Any] = {}
    for idx in range(count):
        if draw(st.booleans()):
            raw_splits[f"e{idx}"] = draw(
                st.one_of(_JSON_SCALAR, st.lists(st.integers(), max_size=2))
            )
            continue
        entry: dict[str, Any] = {}
        for field in ("date", "numerator", "denominator"):
            if draw(st.booleans()):
                entry[field] = draw(_SPLIT_FIELD_VALUE)
        raw_splits[f"e{idx}"] = entry
    return raw_splits


@settings(deadline=None, max_examples=100)
@given(raw_splits=_yahoo_split_entries())
def test_parse_yahoo_splits_arbitrary_entries_return_valid_sorted_splits(
    raw_splits: dict[str, Any],
) -> None:
    payload = {"chart": {"result": [{"events": {"splits": raw_splits}}]}}
    parsed = quote._parse_yahoo_splits(payload)
    _assert_valid_yahoo_splits(parsed)


@st.composite
def _mixed_yahoo_splits_payload(
    draw: st.DrawFn,
) -> tuple[dict[str, Any], list[Split]]:
    count = draw(st.integers(min_value=0, max_value=10))
    raw_splits: dict[str, Any] = {}
    expected: list[Split] = []
    for idx in range(count):
        key = f"s{idx}"
        if draw(st.booleans()):
            ts = draw(_SPLIT_TIMESTAMP)
            num = draw(_POSITIVE_SPLIT_TERM)
            den = draw(_POSITIVE_SPLIT_TERM)
            raw_splits[key] = {"date": ts, "numerator": num, "denominator": den}
            expected.append(
                Split(
                    datetime.fromtimestamp(ts, tz=UTC).date(),
                    float(num) / float(den),
                )
            )
        else:
            raw_splits[key] = draw(
                st.one_of(
                    st.none(),
                    st.text(max_size=8),
                    st.just({"date": 1795185000, "numerator": 0, "denominator": 1}),
                    st.just({"date": 1795185000, "numerator": True, "denominator": 1}),
                    st.just({"date": 1795185000, "numerator": 2, "denominator": -1}),
                    st.just({"date": "bad", "numerator": 2, "denominator": 1}),
                    st.just(
                        {"date": 1795185000, "numerator": 1e308, "denominator": 1e-308}
                    ),
                    st.just(
                        {"date": 1795185000, "numerator": 1e-308, "denominator": 1e308}
                    ),
                )
            )
    expected.sort(key=lambda s: s.ex_date)
    return {"chart": {"result": [{"events": {"splits": raw_splits}}]}}, expected


@settings(deadline=None, max_examples=100)
@given(case=_mixed_yahoo_splits_payload())
def test_parse_yahoo_splits_valid_entries_parse_ratio_and_skip_malformed(
    case: tuple[dict[str, Any], list[Split]],
) -> None:
    payload, expected = case
    parsed = quote._parse_yahoo_splits(payload)
    _assert_valid_yahoo_splits(parsed)
    assert parsed == expected


_BACKTEST_NAV = st.floats(
    min_value=1e-4,
    max_value=1e9,
    allow_nan=False,
    allow_infinity=False,
)
_BACKTEST_NON_NEG_NAV = st.floats(
    min_value=0.0,
    max_value=1e9,
    allow_nan=False,
    allow_infinity=False,
)
_BACKTEST_TAXONOMIES = ("us-gaap", "dei", "ifrs-full")
_BACKTEST_TAGS = ("Revenues", "NetIncomeLoss", "Assets", "Cash")
_BACKTEST_UNITS = ("USD", "shares")
_BACKTEST_TICKERS = ("AAA", "BBB", "CCC", "DDD")


@st.composite
def _companyfacts_for_cutoff(
    draw: st.DrawFn,
) -> tuple[date, dict[str, Any], dict[str, Any]]:
    as_of = draw(st.dates(min_value=date(2005, 1, 1), max_value=date(2030, 12, 31)))
    cutoff = as_of.isoformat()
    facts: dict[str, Any] = {}
    expected_facts: dict[str, Any] = {}

    taxonomies = draw(
        st.lists(st.sampled_from(_BACKTEST_TAXONOMIES), max_size=3, unique=True)
    )
    for taxonomy in taxonomies:
        tags = draw(st.lists(st.sampled_from(_BACKTEST_TAGS), max_size=4, unique=True))
        raw_tags: dict[str, Any] = {}
        kept_tags: dict[str, Any] = {}
        for tag in tags:
            units = draw(
                st.lists(st.sampled_from(_BACKTEST_UNITS), max_size=2, unique=True)
            )
            raw_units: dict[str, Any] = {}
            kept_units: dict[str, list[dict[str, Any]]] = {}
            for unit_name in units:
                entries = draw(
                    st.lists(
                        st.fixed_dictionaries(
                            {
                                "val": _FINITE_AMOUNT,
                                "fy": _YEAR,
                                "filed": st.one_of(
                                    st.none(),
                                    st.integers(min_value=-1800, max_value=1800).map(
                                        lambda d: (as_of + timedelta(days=d)).isoformat()
                                    ),
                                    st.just(cutoff),
                                    st.just(f"{cutoff}T23:59:59Z"),
                                ),
                            }
                        ),
                        max_size=6,
                    )
                )
                if draw(st.booleans()):
                    entries = [
                        {k: v for k, v in entry.items() if k != "filed"}
                        if entry["filed"] is None
                        else entry
                        for entry in entries
                    ]
                raw_units[unit_name] = entries
                kept = [
                    entry
                    for entry in entries
                    if isinstance(filed := entry.get("filed"), str)
                    and filed[:10] <= cutoff
                ]
                if kept:
                    kept_units[unit_name] = kept
            label = f"{tag} label"
            raw_tags[tag] = {"label": label, "units": raw_units}
            if kept_units:
                kept_tags[tag] = {"label": label, "units": kept_units}
        facts[taxonomy] = raw_tags
        if kept_tags:
            expected_facts[taxonomy] = kept_tags

    companyfacts: dict[str, Any] = {
        "cik": draw(st.integers(min_value=1, max_value=999999)),
        "entityName": draw(st.text(max_size=24)),
        "facts": facts,
    }
    if draw(st.booleans()):
        companyfacts[_LATEST_FILED_KEY] = cutoff
    return as_of, companyfacts, expected_facts


@settings(deadline=None, max_examples=100)
@given(case=_companyfacts_for_cutoff())
def test_filter_companyfacts_by_date_drops_future_and_preserves_on_or_before(
    case: tuple[date, dict[str, Any], dict[str, Any]],
) -> None:
    as_of, companyfacts, expected_facts = case
    original = copy.deepcopy(companyfacts)
    filtered = backtest.filter_companyfacts_by_date(companyfacts, as_of)

    assert companyfacts == original
    assert _LATEST_FILED_KEY not in filtered
    assert filtered["cik"] == original["cik"]
    assert filtered["entityName"] == original["entityName"]
    assert filtered["facts"] == expected_facts


@settings(deadline=None, max_examples=100)
@given(nav_series=st.lists(_BACKTEST_NON_NEG_NAV, min_size=0, max_size=40))
def test_compute_max_drawdown_stays_within_unit_interval(
    nav_series: list[float],
) -> None:
    drawdown = backtest.compute_max_drawdown(nav_series)
    assert -1.0 <= drawdown <= 0.0
    if not nav_series:
        assert drawdown == 0.0


@settings(deadline=None, max_examples=100)
@given(nav_series=st.lists(_BACKTEST_NAV, min_size=0, max_size=40).map(sorted))
def test_compute_max_drawdown_is_zero_for_non_decreasing_positive_nav(
    nav_series: list[float],
) -> None:
    assert backtest.compute_max_drawdown(nav_series) == 0.0


@settings(deadline=None, max_examples=100)
@given(
    nav_start=_BACKTEST_NAV,
    nav_end=_BACKTEST_NAV,
    years=st.integers(min_value=1, max_value=100),
)
def test_compute_cagr_matches_formula(
    nav_start: float,
    nav_end: float,
    years: int,
) -> None:
    actual = backtest.compute_cagr(nav_start, nav_end, years)
    expected = (nav_end / nav_start) ** (1 / years) - 1
    assert math.isfinite(actual)
    assert math.isclose(actual, expected, rel_tol=1e-12, abs_tol=1e-12)
    assert backtest.compute_cagr(nav_start, nav_start, years) == 0.0


@settings(deadline=None, max_examples=100)
@given(
    total_groups=st.integers(min_value=0, max_value=100),
    a=st.integers(min_value=-5, max_value=105),
    b=st.integers(min_value=-5, max_value=105),
)
def test_meets_group_coverage_is_monotonic_in_eligible_groups(
    total_groups: int,
    a: int,
    b: int,
) -> None:
    lo, hi = (a, b) if a <= b else (b, a)
    if backtest.meets_group_coverage(lo, total_groups):
        assert backtest.meets_group_coverage(hi, total_groups)
    if total_groups <= 0:
        assert not backtest.meets_group_coverage(hi, total_groups)
    else:
        assert not backtest.meets_group_coverage(0, total_groups)
        assert backtest.meets_group_coverage(total_groups, total_groups)


@st.composite
def _zero_or_unfilled_basket(
    draw: st.DrawFn,
) -> tuple[
    dict[str, float],
    dict[str, backtest.PriceHistory],
    list[date],
    date,
    date,
    float,
]:
    d_start = draw(st.dates(min_value=date(2005, 1, 1), max_value=date(2028, 12, 31)))
    hold_span = draw(st.integers(min_value=1, max_value=400))
    d_end = d_start + timedelta(days=hold_span)
    hold_dates = sorted(
        draw(
            st.lists(
                st.dates(min_value=d_start + timedelta(days=1), max_value=d_end),
                max_size=15,
                unique=True,
            )
        )
    )
    tickers = draw(
        st.lists(st.sampled_from(_BACKTEST_TICKERS), max_size=4, unique=True)
    )
    weights = {ticker: 0.0 for ticker in tickers}
    histories: dict[str, backtest.PriceHistory] = {}
    for ticker in tickers:
        adjcloses: dict[date, float] = {
            d_start: draw(_BACKTEST_NAV),
            d_end: draw(_BACKTEST_NAV),
        }
        for d in hold_dates:
            if d != d_end and draw(st.booleans()):
                adjcloses[d] = draw(_BACKTEST_NAV)
        histories[ticker] = backtest.PriceHistory(
            ticker=ticker,
            dates=sorted(adjcloses),
            closes=dict(adjcloses),
            adjcloses=adjcloses,
            splits=[],
        )
    start_nav = draw(_BACKTEST_NAV)
    return weights, histories, hold_dates, d_start, d_end, start_nav


@settings(deadline=None, max_examples=100)
@given(case=_zero_or_unfilled_basket())
def test_daily_basket_nav_is_constant_when_weights_are_zero_or_unfilled(
    case: tuple[
        dict[str, float],
        dict[str, backtest.PriceHistory],
        list[date],
        date,
        date,
        float,
    ],
) -> None:
    weights, histories, hold_dates, d_start, d_end, start_nav = case
    daily_nav, hold_return = backtest._daily_basket_nav(
        weights, histories, hold_dates, d_start, d_end, start_nav
    )
    assert daily_nav == [start_nav] * len(hold_dates)
    assert hold_return == 0.0


_STREAM_REQUIRED_GAAP_TAGS = tuple(sorted(_KEEP_US_GAAP_TAGS))
_STREAM_MATURITY_TAGS = (
    f"{_MATURITY_PREFIX}NextTwelveMonths",
    f"{_MATURITY_PREFIX}InYearTwo",
)
_STREAM_UNUSED_GAAP_TAGS = (
    "UnusedCustomTag",
    "SyntheticUnusedAlpha",
    "SyntheticUnusedBeta",
)
_STREAM_DEI_TAGS = (
    "EntityCommonStockSharesOutstanding",
    "EntityPublicFloat",
    "EntityRegistrantName",
)
_STREAM_UNITS = ("USD", "shares", "USD/shares")
_STREAM_ACCNS = (
    "0001-24-000001",
    "0001-25-000002",
    "0009-23-000003",
    "0009-24-000004",
)
_STREAM_FPS = ("FY", "Q1", "Q2", "Q3", "")
_STREAM_FORMS = ("10-K", "10-K/A", "10-KT", "10-Q", "8-K")
_STREAM_OVERFLOW_INT = st.one_of(
    st.integers(min_value=2**63, max_value=2**96),
    st.integers(min_value=-(2**96), max_value=-(2**63) - 1),
)
_STREAM_VALUE = st.one_of(
    st.integers(min_value=-1_000_000_000, max_value=1_000_000_000),
    _FINITE_AMOUNT,
    _STREAM_OVERFLOW_INT,
)
_STREAM_DATE = st.dates(min_value=date(2015, 1, 1), max_value=date(2028, 12, 31))


def _stream_bytes(payload: dict[str, Any]) -> dict[str, Any]:
    raw = json.dumps(payload).encode("utf-8")
    return _stream_parse_companyfacts(io.BytesIO(raw))


def _is_core_gaap_tag(tag: str) -> bool:
    return tag in _KEEP_US_GAAP_TAGS or tag.startswith(_MATURITY_PREFIX)


def _expected_streamed_facts(
    payload: dict[str, Any],
) -> tuple[dict[str, Any], set[str]]:
    facts = payload.get("facts") or {}
    expected: dict[str, Any] = {}
    expected_accn_ends: set[str] = set()

    gaap_out: dict[str, Any] = {}
    for tag, node in (facts.get("us-gaap") or {}).items():
        is_core = _is_core_gaap_tag(tag)
        units_out: dict[str, list[dict[str, Any]]] = {}
        for unit_name, entries in (node.get("units") or {}).items():
            kept_entries: list[dict[str, Any]] = []
            for entry in entries:
                fp_raw = entry.get("fp")
                form_raw = entry.get("form")
                accn = entry.get("accn")
                start_raw = entry.get("start")
                end_raw = entry.get("end")
                filed_raw = entry.get("filed")
                fy_raw = entry.get("fy")
                if (
                    fp_raw == "FY"
                    and str(form_raw or "").startswith("10-K")
                    and accn
                    and fy_raw is not None
                    and isinstance(start_raw, str)
                    and isinstance(end_raw, str)
                ):
                    start_d = date.fromisoformat(start_raw)
                    end_d = date.fromisoformat(end_raw)
                    try:
                        filed_d = (
                            date.fromisoformat(filed_raw)
                            if isinstance(filed_raw, str)
                            else None
                        )
                    except ValueError:
                        filed_d = None
                    if (
                        300 <= (end_d - start_d).days <= 380
                        and (filed_d is None or end_d <= filed_d)
                    ):
                        expected_accn_ends.add(accn)

                fp_up = str(fp_raw or "").upper()
                form_up = str(form_raw or "").upper()
                if (fp_up == "FY" or "10-K" in form_up) and (
                    is_core or (unit_name == "shares" and not start_raw)
                ):
                    kept_entries.append(entry)
            if kept_entries:
                units_out[unit_name] = kept_entries
        if units_out:
            gaap_out[tag] = {"units": units_out}
    if gaap_out:
        expected["us-gaap"] = gaap_out

    dei_shares = (facts.get("dei") or {}).get("EntityCommonStockSharesOutstanding")
    if dei_shares:
        dei_units = {
            unit_name: list(entries)
            for unit_name, entries in (dei_shares.get("units") or {}).items()
            if entries
        }
        if dei_units:
            expected["dei"] = {
                "EntityCommonStockSharesOutstanding": {"units": dei_units}
            }

    return expected, expected_accn_ends


@st.composite
def _stream_fact_entry(
    draw: st.DrawFn,
    *,
    force_overflow: bool = False,
) -> dict[str, Any]:
    end_d = draw(_STREAM_DATE)
    entry: dict[str, Any] = {
        "end": end_d.isoformat(),
        "val": draw(_STREAM_OVERFLOW_INT if force_overflow else _STREAM_VALUE),
        "accn": draw(st.sampled_from(_STREAM_ACCNS)),
        "fy": draw(_YEAR),
        "fp": draw(st.sampled_from(_STREAM_FPS)),
        "form": draw(st.sampled_from(_STREAM_FORMS)),
    }
    if draw(st.booleans()):
        duration = draw(
            st.one_of(
                st.integers(min_value=60, max_value=120),
                st.integers(min_value=300, max_value=380),
                st.integers(min_value=381, max_value=450),
            )
        )
        entry["start"] = (end_d - timedelta(days=duration)).isoformat()
    filed_choice = draw(
        st.one_of(
            st.integers(min_value=-30, max_value=120).map(
                lambda delta: (end_d + timedelta(days=delta)).isoformat()
            ),
            st.none(),
            st.just("not-a-date"),
        )
    )
    if filed_choice is not None:
        entry["filed"] = filed_choice
    return entry


@st.composite
def _stream_companyfacts_payload(
    draw: st.DrawFn,
    *,
    require_overflow: bool = False,
) -> dict[str, Any]:
    gaap_tags = draw(
        st.lists(
            st.one_of(
                st.sampled_from(_STREAM_REQUIRED_GAAP_TAGS),
                st.sampled_from(_STREAM_MATURITY_TAGS),
                st.sampled_from(_STREAM_UNUSED_GAAP_TAGS),
            ),
            max_size=4,
            unique=True,
        )
    )
    dei_tags = draw(st.lists(st.sampled_from(_STREAM_DEI_TAGS), max_size=3, unique=True))

    us_gaap: dict[str, Any] = {}
    for tag in gaap_tags:
        units = draw(st.lists(st.sampled_from(_STREAM_UNITS), max_size=2, unique=True))
        unit_map = {
            unit: draw(st.lists(_stream_fact_entry(), min_size=1, max_size=3))
            for unit in units
        }
        us_gaap[tag] = {"label": f"{tag} label", "units": unit_map}

    dei: dict[str, Any] = {}
    for tag in dei_tags:
        units = draw(st.lists(st.sampled_from(_STREAM_UNITS), max_size=2, unique=True))
        unit_map = {
            unit: draw(st.lists(_stream_fact_entry(), min_size=1, max_size=2))
            for unit in units
        }
        dei[tag] = {"units": unit_map}

    if require_overflow:
        overflow_entry = draw(_stream_fact_entry(force_overflow=True))
        target = draw(st.sampled_from(("required_gaap", "unused_gaap", "unused_dei")))
        if target == "required_gaap":
            overflow_entry["fp"] = "FY"
            overflow_entry["form"] = "10-K"
            tag = draw(st.sampled_from(_STREAM_REQUIRED_GAAP_TAGS))
            us_gaap.setdefault(tag, {"units": {}})["units"].setdefault("USD", []).append(
                overflow_entry
            )
        elif target == "unused_gaap":
            tag = draw(st.sampled_from(_STREAM_UNUSED_GAAP_TAGS))
            us_gaap.setdefault(tag, {"units": {}})["units"].setdefault("USD", []).append(
                overflow_entry
            )
        else:
            dei.setdefault("EntityPublicFloat", {"units": {}})["units"].setdefault(
                "USD", []
            ).append(overflow_entry)

    facts: dict[str, Any] = {}
    if us_gaap:
        facts["us-gaap"] = us_gaap
    if dei:
        facts["dei"] = dei
    return {
        "cik": draw(st.integers(min_value=1, max_value=999_999_999)),
        "entityName": draw(st.text(max_size=24)),
        "facts": facts,
    }


def _assert_stream_equivalence(payload: dict[str, Any]) -> None:
    streamed = _stream_bytes(payload)
    expected_facts, expected_accn_ends = _expected_streamed_facts(payload)

    assert streamed["cik"] == payload["cik"]
    assert streamed["entityName"] == payload["entityName"]
    assert streamed["facts"] == expected_facts
    assert latest_filed(streamed) == latest_filed(payload)
    assert set(streamed[_FY_META_KEY]["accn_end"]) == expected_accn_ends

    for tag in streamed["facts"].get("dei", {}):
        assert tag == "EntityCommonStockSharesOutstanding"
    for tag, node in streamed["facts"].get("us-gaap", {}).items():
        if not _is_core_gaap_tag(tag):
            assert list(node["units"]) == ["shares"]
            assert all(not entry.get("start") for entry in node["units"]["shares"])


@settings(deadline=None, max_examples=100)
@given(payload=_stream_companyfacts_payload())
def test_stream_parse_companyfacts_filtering_and_latest_filed(
    payload: dict[str, Any],
) -> None:
    _assert_stream_equivalence(payload)


@settings(deadline=None, max_examples=100)
@given(payload=_stream_companyfacts_payload(require_overflow=True))
def test_stream_parse_companyfacts_large_integers_match_unstreamed(
    payload: dict[str, Any],
) -> None:
    _assert_stream_equivalence(payload)


@settings(deadline=None, max_examples=100)
@given(
    succ_raw=_stream_companyfacts_payload(),
    pred_raw=_stream_companyfacts_payload(),
)
def test_merge_predecessor_facts_latest_filed_and_meta_union(
    succ_raw: dict[str, Any],
    pred_raw: dict[str, Any],
) -> None:
    succ = _stream_bytes(succ_raw)
    pred = _stream_bytes(pred_raw)
    succ_before = copy.deepcopy(succ)
    pred_before = copy.deepcopy(pred)

    merged = merge_predecessor_facts(succ, pred)

    assert succ == succ_before
    assert pred == pred_before
    assert merged["cik"] == succ["cik"]
    assert merged["entityName"] == succ["entityName"]

    candidates = [d for d in (latest_filed(succ), latest_filed(pred)) if d is not None]
    expected_latest = max(candidates) if candidates else None
    assert latest_filed(merged) == expected_latest

    for field in ("accn_end", "accn_fy", "accn_form"):
        succ_map = succ[_FY_META_KEY][field]
        pred_map = pred[_FY_META_KEY][field]
        merged_map = merged[_FY_META_KEY][field]
        assert set(merged_map) == set(succ_map) | set(pred_map)
        for accn, value in merged_map.items():
            expected_value = succ_map[accn] if accn in succ_map else pred_map[accn]
            assert value == expected_value


_CACHE_KEYS = ("k0", "k1", "k2", "k3", "k4")


class _CompanyfactsMemCacheStateMachine(RuleBasedStateMachine):
    def __init__(self) -> None:
        super().__init__()
        self.cache = _CompanyfactsMemCache(
            max_bytes=0,
            ttl_s=1,
            size_fn=lambda payload: int(payload["bytes"]),
        )
        self.max_bytes = 0
        self.ttl_s = 1
        self.now = 0
        self.model: OrderedDict[str, tuple[int, dict[str, Any], int]] = OrderedDict()
        self._seq = 0

    def _model_total_bytes(self) -> int:
        return sum(size for _, _, size in self.model.values())

    def _purge_model_expired(self) -> None:
        expired = [
            key
            for key, (stored_at, _, _) in self.model.items()
            if self.now - stored_at >= self.ttl_s
        ]
        for key in expired:
            del self.model[key]

    def _apply_put(self, key: str, size: int) -> None:
        payload = {"bytes": size, "seq": self._seq}
        self._seq += 1
        warm_other_keys = {
            k
            for k, (stored_at, _, _) in self.model.items()
            if k != key and self.now - stored_at < self.ttl_s
        }
        inserted = self.cache.put(key, payload, now=self.now)

        if self.max_bytes == 0:
            self.model.clear()
            assert inserted is False
            assert len(self.cache) == 0
            assert self.cache.total_bytes == 0
            return

        self._purge_model_expired()
        self.model.pop(key, None)

        if size > self.max_bytes:
            assert inserted is False
            assert key not in self.cache
            assert warm_other_keys <= set(self.cache.keys())
            return

        self.model[key] = (self.now, payload, size)
        while self.model and self._model_total_bytes() > self.max_bytes:
            self.model.popitem(last=False)
        assert inserted is True

    @initialize(
        max_bytes=st.integers(min_value=0, max_value=300),
        ttl_s=st.integers(min_value=1, max_value=10),
    )
    def setup_cache(self, max_bytes: int, ttl_s: int) -> None:
        self.max_bytes = max_bytes
        self.ttl_s = ttl_s
        self.now = 0
        self.model = OrderedDict()
        self._seq = 0
        self.cache = _CompanyfactsMemCache(
            max_bytes=max_bytes,
            ttl_s=ttl_s,
            size_fn=lambda payload: int(payload["bytes"]),
        )

    @rule(key=st.sampled_from(_CACHE_KEYS))
    def get(self, key: str) -> None:
        was_expired = (
            key in self.model and self.now - self.model[key][0] >= self.ttl_s
        )
        result = self.cache.get(key, now=self.now)
        if was_expired:
            assert result is None
            assert key not in self.cache
        if self.max_bytes == 0:
            self.model.clear()
            assert result is None
            return
        self._purge_model_expired()
        entry = self.model.get(key)
        if entry is None:
            assert result is None
            return
        assert result is entry[1]
        self.model.move_to_end(key)

    @rule(
        key=st.sampled_from(_CACHE_KEYS),
        size=st.integers(min_value=0, max_value=350),
    )
    def put(self, key: str, size: int) -> None:
        self._apply_put(key, size)

    @precondition(lambda self: bool(self.model))
    @rule(data=st.data(), size=st.integers(min_value=0, max_value=350))
    def overwrite(self, data: st.DataObject, size: int) -> None:
        key = data.draw(st.sampled_from(list(self.model)))
        self._apply_put(key, size)

    @rule(
        key=st.sampled_from(_CACHE_KEYS),
        extra=st.integers(min_value=1, max_value=200),
    )
    def put_oversized(self, key: str, extra: int) -> None:
        self._apply_put(key, self.max_bytes + extra)

    @rule(delta=st.integers(min_value=0, max_value=12))
    def advance_clock(self, delta: int) -> None:
        self.now += delta

    @rule()
    def clear(self) -> None:
        self.cache.clear()
        self.model.clear()
        assert len(self.cache) == 0
        assert self.cache.total_bytes == 0
        assert list(self.cache.keys()) == []

    @invariant()
    def cache_invariants(self) -> None:
        assert self.cache.total_bytes <= self.cache.max_bytes
        assert self.cache.total_bytes == sum(
            entry.size_bytes for entry in self.cache._entries.values()
        )
        assert len(self.cache) == len(self.model)
        assert list(self.cache.keys()) == list(self.model.keys())
        assert self.cache.total_bytes == self._model_total_bytes()
        for key, entry in self.cache._entries.items():
            stored_at, payload, size_bytes = self.model[key]
            assert entry.stored_at == stored_at
            assert entry.payload is payload
            assert entry.size_bytes == size_bytes


def test_companyfacts_mem_cache_state_machine() -> None:
    run_state_machine_as_test(
        _CompanyfactsMemCacheStateMachine,
        settings=settings(max_examples=100, stateful_step_count=40, deadline=None),
    )
