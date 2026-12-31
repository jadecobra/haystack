"""Statement source for the locked ratio table."""

from __future__ import annotations

import contextvars
import os
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from app import fixture
from app.classification import OE_BASIS_FINANCIAL, classify, is_financial_company
from app.metrics import (
    FIELDS,
    LOCKED_LABELS,
    NTAV_COMPONENT_TAGS,
    NTAV_EQUITY_KEY,
    NTAV_EQUITY_TAG,
    SCHEMA_VERSION,
    TREASURY_LABEL,
    StatementRow,
    build_table,
    groups_payload,
)
from app.payback import build_payback
from app.peer_metrics import with_rows
from app.sic_peers import sic_peers_for


def _env_force_fixture() -> bool:
    return os.environ.get("HAYSTACK_PREFER_FIXTURE", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _env_fixture_unknown_tickers() -> frozenset[str]:
    raw = os.environ.get("HAYSTACK_FIXTURE_UNKNOWN_TICKERS", "")
    return frozenset(t.strip().upper() for t in raw.split(",") if t.strip())


def _fixture_dgs30_meta(treasury: dict[int, float]) -> tuple[float | None, str | None]:
    if not treasury:
        return None, None
    last_y = max(treasury.keys())
    rate = float(treasury[last_y])
    return round(rate * 100.0, 2), f"{last_y}-12-31"


def _safe_peers(ticker: str) -> dict[str, Any] | None:
    # Every ticker, S&P 500 included, gets peers from the precomputed map
    # ranked GICS (S&P 1500) -> NASDAQ ICB -> SEC SIC (no SEC request).
    # Comparison rows (#56): screen snapshot for S&P names, peer_metrics for
    # the rest; dash row when neither has the ticker. Never drop a row.
    try:
        block = sic_peers_for(ticker)
        if block is None:
            return None
        return with_rows(ticker, block)
    except Exception:  # noqa: BLE001 - peers are optional; never fail analyze
        return None


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000.0, 1)


_ANALYZE_TIMINGS: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "analyze_timings",
    default=None,
)


def bind_analyze_timings_sink() -> tuple[
    dict[str, Any],
    contextvars.Token[dict[str, Any] | None],
]:
    sink: dict[str, Any] = {}
    return sink, _ANALYZE_TIMINGS.set(sink)


def _record_timings(timings_data: dict[str, Any]) -> None:
    sink = _ANALYZE_TIMINGS.get()
    if sink is not None:
        sink.update(timings_data)


def restore_analyze_timings(token: contextvars.Token[dict[str, Any] | None]) -> None:
    _ANALYZE_TIMINGS.reset(token)


def _fetch_edgar_facts(
    ticker: str,
    facts_meta: dict[str, Any],
) -> tuple[list[int], dict[int, StatementRow], str, str | None, float]:
    from app import edgar

    t_facts = time.perf_counter()
    try:
        years, statements, cik, company_name = edgar.statements_for_ticker(
            ticker,
            meta=facts_meta,
        )
    except (ValueError, edgar.CompanyfactsBusy):
        raise
    except Exception as exc:
        raise ValueError(f"edgar fetch failed for {ticker}: {exc}") from exc
    return years, statements, cik, company_name, _ms(t_facts)


def _fetch_dgs30_latest() -> tuple[float | None, str | None, float | None, float]:
    from app import fred

    t_dgs30 = time.perf_counter()
    try:
        latest = fred.latest_dgs30()
        return (
            float(latest["pct"]),
            str(latest["as_of"]),
            float(latest["rate"]),
            _ms(t_dgs30),
        )
    except Exception:  # noqa: BLE001 - fail-soft: DGS30 is optional
        return None, None, None, _ms(t_dgs30)


def _fetch_quote_close(ticker: str) -> tuple[float | None, str | None, float]:
    from app.quote import previous_close as fetch_previous_close

    t_quote = time.perf_counter()
    try:
        quote = fetch_previous_close(ticker)
        if quote:
            as_of_q = quote.get("as_of")
            return (
                float(quote["price"]),
                str(as_of_q) if as_of_q else None,
                _ms(t_quote),
            )
    except Exception:  # noqa: BLE001, S110 - fail-soft: previous close is optional
        pass
    return None, None, _ms(t_quote)


def _fetch_fiscal_year_end_prices(
    ticker: str,
    years: list[int],
) -> dict[str, float] | None:
    from app.quote import fiscal_year_end_prices as fetch_fy_end_prices

    try:
        prices = fetch_fy_end_prices(ticker, years)
    except Exception:  # noqa: BLE001 - fail-soft: historical prices are optional
        return None
    return prices or None


def analyze(
    ticker: str,
    *,
    prefer_fixture: bool = False,
    include_timings: bool = False,
    _concurrent: bool = True,
) -> dict[str, Any]:
    ticker = ticker.upper().strip()
    if not ticker or len(ticker) > 8 or not ticker.replace(".", "").isalnum():
        raise ValueError("invalid ticker")

    t0 = time.perf_counter()
    use_fixture = prefer_fixture or _env_force_fixture()
    if use_fixture:
        if ticker in _env_fixture_unknown_tickers():
            raise ValueError(f"unknown ticker / no CIK for {ticker}")
        years, fixture_statements, treasury = fixture.statements_for(ticker)
        fixture_prev_close = 100.0
        rows = build_table(years, fixture_statements, treasury, previous_close=fixture_prev_close)
        pct, as_of = _fixture_dgs30_meta(treasury)
        fixture_rate = float(treasury[max(treasury)]) if treasury else None
        year_labels = [str(y) for y in years]
        company_name = "Apple Inc." if ticker == "AAPL" else None
        out: dict[str, Any] = {
            "ticker": ticker,
            "company_name": company_name,
            "years": year_labels,
            "rows": rows,
            "source": "fixture",
            "status": "success",
            "message": f"{len(LOCKED_LABELS)} locked metrics, {len(years)} years (fixture)",
            "treasury_label": TREASURY_LABEL,
            "treasury_dgs30_pct": pct,
            "treasury_dgs30_as_of": as_of,
            "previous_close": fixture_prev_close,
            "previous_close_as_of": None,
            "groups": groups_payload(),
            "schema_version": SCHEMA_VERSION,
            "labels": list(LOCKED_LABELS),
            "cik": "320193" if ticker == "AAPL" else None,
            "payback": build_payback(
                price=fixture_prev_close,
                years=year_labels,
                rows=rows,
                treasury_rate_decimal=fixture_rate,
            ),
            "classification": classify(ticker, allow_network=False),
            "peers": _safe_peers(ticker),
            "oe_basis_note": OE_BASIS_FINANCIAL if is_financial_company(ticker) else None,
        }
        timings_data = {
            "cache_hit": True,
            "cache_source": None,
            "facts_ms": 0.0,
            "metrics_ms": 0.0,
            "quote_ms": 0.0,
            "total_ms": _ms(t0),
        }
        _record_timings(timings_data)
        if include_timings:
            out["timings"] = timings_data
        return out

    from app import fred

    facts_meta: dict[str, Any] = {}
    if _concurrent:
        pool = ThreadPoolExecutor(max_workers=3)
        facts_fut = pool.submit(_fetch_edgar_facts, ticker, facts_meta)
        dgs30_fut = pool.submit(_fetch_dgs30_latest)
        quote_fut = pool.submit(_fetch_quote_close, ticker)
        try:
            years, statements, cik, company_name, facts_ms = facts_fut.result()
            if not years:
                raise ValueError(f"ticker found, no annual 10-K facts for {ticker}")
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            raise
        dgs30_pct, dgs30_as_of, dgs30_rate, dgs30_ms = dgs30_fut.result()
        prev_close, prev_close_as_of, quote_ms = quote_fut.result()
        pool.shutdown(wait=True)
    else:
        years, statements, cik, company_name, facts_ms = _fetch_edgar_facts(
            ticker,
            facts_meta,
        )
        if not years:
            raise ValueError(f"ticker found, no annual 10-K facts for {ticker}")
        dgs30_pct, dgs30_as_of, dgs30_rate, dgs30_ms = _fetch_dgs30_latest()
        prev_close, prev_close_as_of, quote_ms = _fetch_quote_close(ticker)

    t_metrics = time.perf_counter()
    try:
        treasury = fred.treasury_for_years(years)
    except Exception:  # noqa: BLE001 - fail-soft: treasury columns blank
        treasury = {}

    gaps: list[str] = []
    for y in years:
        stmt = statements.get(y) or {}
        missing = [f for f in FIELDS if stmt.get(f) is None]
        if NTAV_EQUITY_KEY in stmt and stmt.get(NTAV_EQUITY_KEY) is None:
            missing.append(NTAV_EQUITY_TAG)
        for key, tag in NTAV_COMPONENT_TAGS:
            if key in stmt and stmt.get(key) is None:
                missing.append(tag)
        if missing:
            gaps.append(f"{y}: {','.join(missing)}")
    gap_note = f"; gaps: {'; '.join(gaps)}" if gaps else ""
    missing_ty = [str(y) for y in years if y not in treasury]
    if missing_ty:
        gap_note += f"; treasury missing: {','.join(missing_ty)}"
    metrics_part_ms = round(dgs30_ms + _ms(t_metrics), 1)

    t_table = time.perf_counter()
    rows = build_table(years, statements, treasury, previous_close=prev_close)
    metrics_ms = round(metrics_part_ms + _ms(t_table), 1)
    year_labels = [str(y) for y in years]

    out = {
        "ticker": ticker,
        "company_name": company_name,
        "years": year_labels,
        "rows": rows,
        "source": "edgar",
        "status": "success",
        "message": (
            f"{len(LOCKED_LABELS)} locked metrics, {len(years)} years "
            f"(edgar CIK {cik}){gap_note}"
        ),
        "treasury_label": TREASURY_LABEL,
        "treasury_dgs30_pct": dgs30_pct,
        "treasury_dgs30_as_of": dgs30_as_of,
        "previous_close": prev_close,
        "previous_close_as_of": prev_close_as_of,
        "fiscal_year_end_prices": _fetch_fiscal_year_end_prices(ticker, years),
        "groups": groups_payload(),
        "schema_version": SCHEMA_VERSION,
        "labels": list(LOCKED_LABELS),
        "cik": str(cik) if cik is not None else None,
        "payback": build_payback(
            price=prev_close,
            years=year_labels,
            rows=rows,
            treasury_rate_decimal=dgs30_rate,
        ),
        "oe_basis_note": OE_BASIS_FINANCIAL if is_financial_company(ticker) else None,
        "classification": classify(ticker, str(cik) if cik is not None else None),
        "peers": _safe_peers(ticker),
    }
    cache_source = facts_meta.get("cache_source")
    timings_data = {
        "cache_hit": cache_source in ("mem", "disk"),
        "cache_source": cache_source,
        "facts_ms": facts_ms,
        "metrics_ms": metrics_ms,
        "quote_ms": quote_ms,
        "total_ms": _ms(t0),
    }
    _record_timings(timings_data)
    if include_timings:
        out["timings"] = timings_data
    return out
