"""Previous-close quote and recent stock splits (no API key).

Quote: Yahoo chart, then NASDAQ summary, then CNBC quote.
Splits: Yahoo chart (query1, then query2), then CNBC quote EventData.
Quote cache 24h (memory + disk); in-flight quote requests coalesce.
Splits cache 24h on disk only. Stale disk is used only if fetches fail.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import threading
import time
from collections import OrderedDict
from concurrent.futures import Future
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, NamedTuple

import httpx

logger = logging.getLogger(__name__)

_UA = "LongMuch/1.0 (contact@longmuch.local)"
_CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache" / "quotes"
_CACHE_TTL_S = 24 * 3600
_FY_PRICES_MEM_MAX_ENTRIES = 512
_SPLITS_MEM_MAX_ENTRIES = 512
_YAHOO_DEFAULT_COOLDOWN_S = 60.0
_YAHOO_MAX_COOLDOWN_S = 3600.0
_SYMBOL_RE = re.compile(r"^[A-Z0-9]+(?:[.-][A-Z0-9]+)*$")

_lock = threading.Lock()
_mem: dict[str, tuple[float, dict[str, Any]]] = {}
_splits_mem: OrderedDict[str, tuple[float, list[Split]]] = OrderedDict()
_fy_prices_mem: OrderedDict[str, tuple[float, dict[str, float]]] = OrderedDict()
_inflight: dict[str, Future] = {}
_yahoo_blocked_until: float = 0.0


def clear_mem_cache() -> None:
    """Clear in-memory caches and reset the Yahoo rate-limit cooldown."""
    global _yahoo_blocked_until
    with _lock:
        _mem.clear()
        _splits_mem.clear()
        _fy_prices_mem.clear()
        _yahoo_blocked_until = 0.0


def _yahoo_is_blocked() -> bool:
    with _lock:
        return time.monotonic() < _yahoo_blocked_until


def _note_yahoo_error(exc: Exception) -> bool:
    """Record a Yahoo HTTP 429 cooldown. Returns True when caller must stop retrying Yahoo."""
    global _yahoo_blocked_until
    if not isinstance(exc, httpx.HTTPStatusError) or exc.response.status_code != 429:
        return False
    cooldown = _YAHOO_DEFAULT_COOLDOWN_S
    raw_retry = exc.response.headers.get("Retry-After")
    if raw_retry is not None:
        try:
            parsed = float(raw_retry.strip())
            if math.isfinite(parsed) and parsed > 0:
                cooldown = min(max(parsed, 1.0), _YAHOO_MAX_COOLDOWN_S)
        except ValueError:
            pass
    with _lock:
        _yahoo_blocked_until = max(_yahoo_blocked_until, time.monotonic() + cooldown)
    logger.warning("Yahoo Finance returned HTTP 429; cooling down for %.0fs", cooldown)
    return True


class Split(NamedTuple):
    ex_date: date
    ratio: float


def _normalize_symbol(ticker: str) -> str | None:
    symbol = ticker.upper().strip()
    if not symbol or not _SYMBOL_RE.fullmatch(symbol):
        return None
    return symbol


def _yahoo_symbol(symbol: str) -> str:
    return symbol.replace(".", "-")


def _read_json(filename: str, *, max_age_s: float | None) -> Any | None:
    base = os.path.normpath(os.path.abspath(_CACHE_DIR))
    target = os.path.normpath(os.path.join(base, filename))
    if not target.startswith(base + os.sep):
        return None
    if not os.path.isfile(target):
        return None
    if max_age_s is not None:
        try:
            age = time.time() - os.stat(target).st_mtime
        except OSError:
            return None
        if age > max_age_s:
            return None
    try:
        with open(target, encoding="utf-8") as fh:
            return json.load(fh)
    except (json.JSONDecodeError, OSError):
        return None


def _write_json(filename: str, payload: Any) -> None:
    base = os.path.normpath(os.path.abspath(_CACHE_DIR))
    target = os.path.normpath(os.path.join(base, filename))
    if not target.startswith(base + os.sep):
        raise ValueError("invalid cache path")
    os.makedirs(base, exist_ok=True)
    tmp = f"{target}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(payload, fh)
    os.replace(tmp, target)


def _read_disk(ticker: str, *, max_age_s: float | None) -> dict[str, Any] | None:
    raw = _read_json(f"{ticker}.json", max_age_s=max_age_s)
    if not isinstance(raw, dict) or raw.get("price") is None:
        return None
    return raw


def _write_disk(ticker: str, payload: dict[str, Any]) -> None:
    _write_json(f"{ticker}.json", payload)


def _read_splits_disk(ticker: str, *, max_age_s: float | None) -> list[Split] | None:
    raw = _read_json(f"{ticker}.splits.json", max_age_s=max_age_s)
    if not isinstance(raw, list):
        return None
    splits: list[Split] = []
    for item in raw:
        if not isinstance(item, dict):
            return None
        raw_ratio = item.get("ratio")
        if raw_ratio is None or isinstance(raw_ratio, bool):
            return None
        try:
            ex_date = date.fromisoformat(str(item["ex_date"]))
            ratio = float(raw_ratio)
        except (KeyError, TypeError, ValueError):
            return None
        if not math.isfinite(ratio) or ratio <= 0:
            return None
        splits.append(Split(ex_date, ratio))
    return splits


def _write_splits_disk(ticker: str, splits: list[Split]) -> None:
    payload = [{"ex_date": s.ex_date.isoformat(), "ratio": s.ratio} for s in splits]
    _write_json(f"{ticker}.splits.json", payload)


def _fy_prices_cache_key(symbol: str, targets: dict[str, date]) -> str:
    joined = ",".join(f"{yr}={targets[yr].isoformat()}" for yr in sorted(targets))
    return f"{symbol}:{joined}"


def _put_splits_mem(symbol: str, splits: list[Split], now: float) -> None:
    with _lock:
        _splits_mem.pop(symbol, None)
        _splits_mem[symbol] = (now, list(splits))
        while len(_splits_mem) > _SPLITS_MEM_MAX_ENTRIES:
            _splits_mem.popitem(last=False)


def _read_fy_prices_disk(
    ticker: str,
    targets: dict[str, date],
    *,
    max_age_s: float | None,
) -> tuple[dict[str, float], dict[str, date]] | None:
    raw = _read_json(f"{ticker}.fy_prices.json", max_age_s=max_age_s)
    if not isinstance(raw, dict):
        return None
    cached_targets = raw.get("targets")
    cached_prices = raw.get("prices")
    if not isinstance(cached_targets, dict) or not isinstance(cached_prices, dict):
        return None
    matched_targets: dict[str, date] = {}
    out: dict[str, float] = {}
    for yr, target_date in targets.items():
        if cached_targets.get(yr) != target_date.isoformat():
            continue
        matched_targets[yr] = target_date
        val = cached_prices.get(yr)
        if val is not None and not isinstance(val, bool):
            try:
                price = float(val)
            except (TypeError, ValueError):
                continue
            if math.isfinite(price) and price > 0:
                out[yr] = round(price, 2)
    if not matched_targets:
        return None
    return out, matched_targets


def _write_fy_prices_disk(
    ticker: str,
    targets: dict[str, date],
    prices: dict[str, float],
) -> None:
    existing = _read_json(f"{ticker}.fy_prices.json", max_age_s=None)
    merged_targets: dict[str, str] = {}
    merged_prices: dict[str, float] = {}
    if isinstance(existing, dict):
        ex_targets = existing.get("targets")
        ex_prices = existing.get("prices")
        if isinstance(ex_targets, dict) and isinstance(ex_prices, dict):
            for yr, iso in ex_targets.items():
                if isinstance(yr, str) and isinstance(iso, str):
                    merged_targets[yr] = iso
                    val = ex_prices.get(yr)
                    if val is not None and not isinstance(val, bool):
                        try:
                            p = float(val)
                        except (TypeError, ValueError):
                            continue
                        if math.isfinite(p) and p > 0:
                            merged_prices[yr] = round(p, 2)
    for yr, d in targets.items():
        merged_targets[yr] = d.isoformat()
        if yr in prices:
            merged_prices[yr] = prices[yr]
        else:
            merged_prices.pop(yr, None)
    payload = {
        "targets": {yr: merged_targets[yr] for yr in sorted(merged_targets)},
        "prices": {yr: merged_prices[yr] for yr in sorted(merged_prices)},
    }
    _write_json(f"{ticker}.fy_prices.json", payload)


def _put_fy_prices_mem(key: str, prices: dict[str, float], now: float) -> None:
    with _lock:
        _fy_prices_mem.pop(key, None)
        _fy_prices_mem[key] = (now, dict(prices))
        while len(_fy_prices_mem) > _FY_PRICES_MEM_MAX_ENTRIES:
            _fy_prices_mem.popitem(last=False)


def _populate_caches_from_chart(
    symbol: str,
    payload: dict[str, Any],
    *,
    covers_recent_splits: bool = False,
) -> None:
    now = time.time()
    quote = _parse_yahoo(payload, allow_chart_previous_close=False)
    if quote is not None:
        with _lock:
            existing_mem = _mem.get(symbol)
            quote_is_fresh = existing_mem is not None and now - existing_mem[0] < _CACHE_TTL_S
        if not quote_is_fresh:
            try:
                _write_disk(symbol, quote)
            except OSError:
                pass
            with _lock:
                _mem[symbol] = (now, quote)
    if covers_recent_splits:
        with _lock:
            existing_splits = _splits_mem.get(symbol)
            splits_is_fresh = existing_splits is not None and now - existing_splits[0] < _CACHE_TTL_S
        if not splits_is_fresh:
            splits = _parse_yahoo_splits(payload)
            try:
                _write_splits_disk(symbol, splits)
            except OSError:
                pass
            _put_splits_mem(symbol, splits, now)


def _parse_yahoo_daily_closes(payload: dict[str, Any]) -> list[tuple[date, float]]:
    """Parse split-adjusted daily closes (never dividend-adjusted adjclose)."""
    if not isinstance(payload, dict):
        return []
    chart = payload.get("chart")
    if not isinstance(chart, dict):
        return []
    results = chart.get("result")
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        return []
    entry = results[0]
    timestamps = entry.get("timestamp")
    indicators = entry.get("indicators")
    if not isinstance(timestamps, list) or not isinstance(indicators, dict):
        return []
    quotes = indicators.get("quote")
    if not isinstance(quotes, list) or not quotes or not isinstance(quotes[0], dict):
        return []
    closes = quotes[0].get("close")
    if not isinstance(closes, list):
        return []
    by_day: dict[date, float] = {}
    for ts, raw_close in zip(timestamps, closes):
        if ts is None or isinstance(ts, bool) or raw_close is None or isinstance(raw_close, bool):
            continue
        try:
            day = datetime.fromtimestamp(int(ts), tz=UTC).date()
            close = float(raw_close)
        except (TypeError, ValueError, OverflowError, OSError):
            continue
        if not math.isfinite(close) or close <= 0:
            continue
        by_day[day] = round(close, 2)
    return sorted(by_day.items(), key=lambda pair: pair[0])


def _fetch_yahoo_daily_closes(
    ticker: str,
    start: date,
    end: date,
    *,
    host: str = "query1.finance.yahoo.com",
) -> list[tuple[date, float]] | None:
    url = f"https://{host}/v8/finance/chart/{_yahoo_symbol(ticker)}"
    period1 = int(datetime.combine(start, datetime.min.time(), tzinfo=UTC).timestamp())
    period2 = int(datetime.combine(end, datetime.min.time(), tzinfo=UTC).timestamp())
    with httpx.Client(timeout=5.0, headers={"User-Agent": _UA}) as client:
        resp = client.get(
            url,
            params={
                "period1": period1,
                "period2": period2,
                "interval": "1d",
                "events": "splits",
            },
        )
        resp.raise_for_status()
        payload = resp.json()
    if not isinstance(payload, dict):
        return None
    chart = payload.get("chart")
    if not isinstance(chart, dict):
        return None
    results = chart.get("result")
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        return None
    today = date.today()
    covers_2y = start <= today - timedelta(days=730) and end >= today - timedelta(days=7)
    _populate_caches_from_chart(ticker, payload, covers_recent_splits=covers_2y)
    return _parse_yahoo_daily_closes(payload)


def _match_fy_end_prices(
    daily_closes: list[tuple[date, float]],
    targets: dict[str, date],
    *,
    window_days: int = 10,
) -> dict[str, float]:
    out: dict[str, float] = {}
    if not daily_closes:
        return out
    for yr, target in targets.items():
        floor = target - timedelta(days=window_days)
        best: float | None = None
        for day, close in daily_closes:
            if day < floor:
                continue
            if day > target:
                break
            best = close
        if best is not None:
            out[yr] = round(best, 2)
    return out


def _parse_yahoo(
    payload: dict[str, Any], *, allow_chart_previous_close: bool = True
) -> dict[str, Any] | None:
    results = (payload.get("chart") or {}).get("result") or []
    if not results:
        return None
    meta = results[0].get("meta") or {}
    raw = meta.get("previousClose")
    if raw is None and allow_chart_previous_close:
        raw = meta.get("chartPreviousClose")
    if raw is None:
        return None
    try:
        price = round(float(raw), 2)
    except (TypeError, ValueError):
        return None
    as_of = None
    ts = meta.get("regularMarketTime")
    if isinstance(ts, (int, float)):
        as_of = datetime.fromtimestamp(int(ts), tz=UTC).date().isoformat()
    return {"price": price, "as_of": as_of}


def _fetch_yahoo(ticker: str) -> dict[str, Any] | None:
    if _yahoo_is_blocked():
        return None
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{_yahoo_symbol(ticker)}"
    try:
        with httpx.Client(timeout=5.0, headers={"User-Agent": _UA}) as client:
            resp = client.get(url, params={"range": "1d", "interval": "1d"})
            resp.raise_for_status()
            return _parse_yahoo(resp.json())
    except httpx.HTTPStatusError as exc:
        _note_yahoo_error(exc)
        raise


def _parse_yahoo_splits(payload: dict[str, Any]) -> list[Split]:
    if not isinstance(payload, dict):
        return []
    chart = payload.get("chart")
    if not isinstance(chart, dict):
        return []
    results = chart.get("result")
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        return []
    events = results[0].get("events")
    if not isinstance(events, dict):
        return []
    raw_splits = events.get("splits")
    if not isinstance(raw_splits, dict):
        return []
    out: list[Split] = []
    for entry in raw_splits.values():
        if not isinstance(entry, dict):
            continue
        raw_date = entry.get("date")
        raw_num = entry.get("numerator")
        raw_den = entry.get("denominator")
        if (
            raw_date is None
            or isinstance(raw_date, bool)
            or raw_num is None
            or isinstance(raw_num, bool)
            or raw_den is None
            or isinstance(raw_den, bool)
        ):
            continue
        try:
            ex_date = datetime.fromtimestamp(int(raw_date), tz=UTC).date()
            num = float(raw_num)
            den = float(raw_den)
        except (TypeError, ValueError, OverflowError, OSError):
            continue
        if not (math.isfinite(num) and math.isfinite(den)) or num <= 0 or den <= 0:
            continue
        ratio = num / den
        if not math.isfinite(ratio) or ratio <= 0:
            continue
        out.append(Split(ex_date, ratio))
    out.sort(key=lambda s: s.ex_date)
    return out


def _fetch_yahoo_splits(
    ticker: str, *, host: str = "query1.finance.yahoo.com"
) -> list[Split] | None:
    url = f"https://{host}/v8/finance/chart/{_yahoo_symbol(ticker)}"
    with httpx.Client(timeout=5.0, headers={"User-Agent": _UA}) as client:
        resp = client.get(
            url, params={"range": "2y", "interval": "3mo", "events": "splits"}
        )
        resp.raise_for_status()
        payload = resp.json()
    if not isinstance(payload, dict):
        return None
    chart = payload.get("chart")
    if not isinstance(chart, dict):
        return None
    results = chart.get("result")
    if not isinstance(results, list) or not results or not isinstance(results[0], dict):
        return None
    _populate_caches_from_chart(ticker, payload, covers_recent_splits=False)
    return _parse_yahoo_splits(payload)


def _parse_nasdaq(payload: dict[str, Any]) -> dict[str, Any] | None:
    data = payload.get("data") or {}
    summary = data.get("summaryData") or {}
    raw = (summary.get("PreviousClose") or {}).get("value")
    if raw is None:
        return None
    text = str(raw).replace("$", "").replace(",", "").strip()
    if not text:
        return None
    try:
        price = round(float(text), 2)
    except (TypeError, ValueError):
        return None
    return {"price": price, "as_of": None}


def _fetch_nasdaq(ticker: str) -> dict[str, Any] | None:
    url = f"https://api.nasdaq.com/api/quote/{ticker}/summary"
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json",
        "Origin": "https://www.nasdaq.com",
        "Referer": "https://www.nasdaq.com",
    }
    with httpx.Client(timeout=5.0, headers=headers) as client:
        resp = client.get(url, params={"assetclass": "stocks"})
        resp.raise_for_status()
        return _parse_nasdaq(resp.json())


def _parse_cnbc(payload: dict[str, Any]) -> dict[str, Any] | None:
    quotes = (payload.get("FormattedQuoteResult") or {}).get("FormattedQuote") or []
    if not quotes or not isinstance(quotes[0], dict):
        return None
    q = quotes[0]
    raw = q.get("previous_day_closing")
    if raw is None:
        return None
    text = str(raw).replace("$", "").replace(",", "").strip()
    if not text:
        return None
    try:
        price = round(float(text), 2)
    except (TypeError, ValueError):
        return None
    as_of = None
    last_time = q.get("last_time")
    if isinstance(last_time, str) and len(last_time) >= 10:
        try:
            as_of = date.fromisoformat(last_time[:10]).isoformat()
        except ValueError:
            as_of = None
    return {"price": price, "as_of": as_of}


def _fetch_cnbc_payload(ticker: str) -> Any:
    cnbc_symbol = ticker.replace("-", ".")
    url = "https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol"
    params = {
        "symbols": cnbc_symbol,
        "requestMethod": "itv",
        "noform": "1",
        "partnerId": "2",
        "fund": "1",
        "exthrs": "1",
        "output": "json",
        "events": "1",
    }
    with httpx.Client(timeout=5.0, headers={"User-Agent": "Mozilla/5.0"}) as client:
        resp = client.get(url, params=params)
        resp.raise_for_status()
        return resp.json()


def _fetch_cnbc(ticker: str) -> dict[str, Any] | None:
    return _parse_cnbc(_fetch_cnbc_payload(ticker))


def _parse_cnbc_splits(
    payload: dict[str, Any], *, today: date | None = None
) -> list[Split] | None:
    if not isinstance(payload, dict):
        return None
    formatted = payload.get("FormattedQuoteResult")
    quotes = formatted.get("FormattedQuote") if isinstance(formatted, dict) else None
    if not isinstance(quotes, list) or not quotes or not isinstance(quotes[0], dict):
        return None
    q = quotes[0]
    event_data = q.get("EventData") or {}
    if not isinstance(event_data, dict):
        return []
    raw_ex = event_data.get("split_ex_date")
    raw_factor = event_data.get("split_factor")
    if not isinstance(raw_ex, str) or not raw_ex.strip():
        return []
    if raw_factor is None or isinstance(raw_factor, bool):
        return []
    try:
        ex_date = datetime.strptime(raw_ex.strip(), "%m/%d/%Y").date()
        factor = float(raw_factor)
    except (TypeError, ValueError):
        return []
    if not math.isfinite(factor) or factor <= 0:
        return []
    ratio = 1.0 / factor
    if not math.isfinite(ratio) or ratio <= 0:
        return []
    cutoff = (today or date.today()) + timedelta(days=3)
    if ex_date > cutoff:
        return []
    return [Split(ex_date, ratio)]


def _fetch_cnbc_splits(ticker: str) -> list[Split] | None:
    return _parse_cnbc_splits(_fetch_cnbc_payload(ticker))


def _fetch_splits(ticker: str) -> tuple[list[Split] | None, list[str]]:
    errors: list[str] = []
    if _yahoo_is_blocked():
        errors.append("yahoo: cooldown")
    else:
        for name, fetcher in (
            (
                "yahoo_query1",
                lambda s: _fetch_yahoo_splits(s, host="query1.finance.yahoo.com"),
            ),
            (
                "yahoo_query2",
                lambda s: _fetch_yahoo_splits(s, host="query2.finance.yahoo.com"),
            ),
        ):
            try:
                result = fetcher(ticker)
            except (httpx.HTTPError, ValueError) as exc:
                errors.append(f"{name}: {type(exc).__name__}")
                if _note_yahoo_error(exc):
                    break
                continue
            if result is not None:
                return result, errors
            errors.append(f"{name}: empty")
    try:
        result = _fetch_cnbc_splits(ticker)
    except (httpx.HTTPError, ValueError) as exc:
        errors.append(f"cnbc: {type(exc).__name__}")
        return None, errors
    if result is not None:
        return result, errors
    errors.append("cnbc: empty")
    return None, errors


def _fetch_quote(ticker: str) -> dict[str, Any] | None:
    for fetcher in (_fetch_yahoo, _fetch_nasdaq, _fetch_cnbc):
        try:
            result = fetcher(ticker)
        except Exception:  # noqa: BLE001 - fail-soft: try next quote source
            result = None
        if result is not None:
            return result
    return None


def previous_close(ticker: str) -> dict[str, Any] | None:
    """Return {price, as_of} for the last completed session, or None on failure."""
    symbol = _normalize_symbol(ticker)
    if not symbol:
        return None

    now = time.time()
    inflight_key = f"quote:{symbol}"
    with _lock:
        hit = _mem.get(symbol)
        if hit and now - hit[0] < _CACHE_TTL_S:
            return dict(hit[1])
        fut = _inflight.get(inflight_key)
        if fut is not None:
            waiter = fut
        else:
            waiter = None
            future: Future = Future()
            _inflight[inflight_key] = future

    if waiter is not None:
        try:
            result = waiter.result()
        except Exception:  # noqa: BLE001 - fail-soft: coalesced waiter gets no quote
            return None
        return dict(result) if result else None

    try:
        fresh = _read_disk(symbol, max_age_s=_CACHE_TTL_S)
        if fresh is not None:
            with _lock:
                _mem[symbol] = (time.time(), fresh)
            future.set_result(fresh)
            return dict(fresh)

        fetched = _fetch_quote(symbol)
        if fetched is not None:
            _write_disk(symbol, fetched)
            with _lock:
                _mem[symbol] = (time.time(), fetched)
            future.set_result(fetched)
            return dict(fetched)

        stale = _read_disk(symbol, max_age_s=None)
        if stale is not None:
            with _lock:
                _mem[symbol] = (time.time(), stale)
            future.set_result(stale)
            return dict(stale)

        future.set_result(None)
        return None
    except Exception as exc:  # noqa: BLE001 - fail-soft: serve stale quote cache
        stale = _read_disk(symbol, max_age_s=None)
        if stale is not None:
            with _lock:
                _mem[symbol] = (time.time(), stale)
            future.set_result(stale)
            return dict(stale)
        future.set_exception(exc)
        return None
    finally:
        with _lock:
            _inflight.pop(inflight_key, None)


def recent_splits(ticker: str) -> list[Split]:
    """Return recent stock splits for ticker; cached 24h in memory + disk, fail-soft to []."""
    symbol = _normalize_symbol(ticker)
    if not symbol:
        return []

    now = time.time()
    inflight_key = f"splits:{symbol}"
    with _lock:
        hit = _splits_mem.get(symbol)
        if hit and now - hit[0] < _CACHE_TTL_S:
            _splits_mem.move_to_end(symbol)
            return list(hit[1])
        if hit is not None:
            _splits_mem.pop(symbol, None)
        fut = _inflight.get(inflight_key)
        if fut is not None:
            waiter = fut
        else:
            waiter = None
            future: Future = Future()
            _inflight[inflight_key] = future

    if waiter is not None:
        try:
            result = waiter.result()
        except Exception:  # noqa: BLE001 - fail-soft: coalesced waiter gets no splits
            return []
        return list(result)

    try:
        fresh = _read_splits_disk(symbol, max_age_s=_CACHE_TTL_S)
        if fresh is not None:
            _put_splits_mem(symbol, fresh, time.time())
            future.set_result(fresh)
            return list(fresh)

        splits, errors = _fetch_splits(symbol)
        if splits is None:
            stale_disk = _read_splits_disk(symbol, max_age_s=None)
            safe_symbol = symbol.replace("\r", "").replace("\n", "")
            logger.warning(
                "all split sources failed for %s (%s); %s",
                safe_symbol,
                ", ".join(errors),
                "using stale cache" if stale_disk is not None else "no cache available",
            )
            fallback = stale_disk if stale_disk is not None else []
            future.set_result(fallback)
            return list(fallback)

        try:
            _write_splits_disk(symbol, splits)
        except OSError:
            pass
        _put_splits_mem(symbol, splits, time.time())
        future.set_result(splits)
        return list(splits)
    except Exception as exc:  # noqa: BLE001 - fail-soft: serve stale splits cache
        stale_disk = _read_splits_disk(symbol, max_age_s=None)
        fallback = stale_disk if stale_disk is not None else []
        future.set_exception(exc)
        return list(fallback)
    finally:
        with _lock:
            _inflight.pop(inflight_key, None)


def fiscal_year_end_prices(
    ticker: str,
    years: list[int] | list[str],
    *,
    period_ends: dict[int, date] | dict[str, date] | None = None,
) -> dict[str, float]:
    """Return {year: closing_price} aligned to each fiscal period end; fail-soft to {}."""
    symbol = _normalize_symbol(ticker)
    if not symbol or not years:
        return {}

    normalized_ends: dict[str, date] = {
        str(k): v for k, v in (period_ends or {}).items() if isinstance(v, date)
    }
    targets: dict[str, date] = {}
    for raw_y in years:
        try:
            y_int = int(raw_y)
        except (TypeError, ValueError):
            continue
        y_str = str(y_int)
        end_date = normalized_ends.get(y_str)
        targets[y_str] = end_date if end_date is not None else date(y_int, 12, 31)

    if not targets:
        return {}

    key = _fy_prices_cache_key(symbol, targets)
    inflight_key = f"fy:{key}"
    now = time.time()
    with _lock:
        hit = _fy_prices_mem.get(key)
        if hit and now - hit[0] < _CACHE_TTL_S:
            _fy_prices_mem.move_to_end(key)
            return dict(hit[1])
        if hit is not None:
            _fy_prices_mem.pop(key, None)
        fut = _inflight.get(inflight_key)
        if fut is not None:
            waiter = fut
        else:
            waiter = None
            future: Future = Future()
            _inflight[inflight_key] = future

    if waiter is not None:
        try:
            result = waiter.result()
        except Exception:  # noqa: BLE001 - fail-soft: coalesced waiter gets no prices
            return {}
        return dict(result)

    try:
        cached_prices: dict[str, float] = {}
        missing_targets: dict[str, date] = dict(targets)
        fresh = _read_fy_prices_disk(symbol, targets, max_age_s=_CACHE_TTL_S)
        if fresh is not None:
            fresh_prices, matched_targets = fresh
            cached_prices.update(fresh_prices)
            for yr in matched_targets:
                missing_targets.pop(yr, None)
            if not missing_targets:
                _put_fy_prices_mem(key, cached_prices, now)
                future.set_result(cached_prices)
                return dict(cached_prices)

        start = min(missing_targets.values()) - timedelta(days=10)
        end = max(missing_targets.values()) + timedelta(days=2)
        closes: list[tuple[date, float]] | None = None
        errors: list[str] = []
        if _yahoo_is_blocked():
            errors.append("yahoo: cooldown")
        else:
            for host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com"):
                try:
                    result = _fetch_yahoo_daily_closes(symbol, start, end, host=host)
                except (httpx.HTTPError, ValueError) as exc:
                    errors.append(f"{host}: {type(exc).__name__}")
                    if _note_yahoo_error(exc):
                        break
                    continue
                if result is not None:
                    closes = result
                    break
                errors.append(f"{host}: empty")

        if closes is None:
            stale = _read_fy_prices_disk(symbol, targets, max_age_s=None)
            safe_symbol = symbol.replace("\r", "").replace("\n", "")
            logger.warning(
                "fiscal year-end price fetch failed for %s (%s); %s",
                safe_symbol,
                ", ".join(errors),
                "using stale cache" if stale is not None else "no cache available",
            )
            if stale is not None:
                stale_prices, _ = stale
                merged = {**stale_prices, **cached_prices}
                _put_fy_prices_mem(key, merged, now)
                future.set_result(merged)
                return dict(merged)
            future.set_result(cached_prices)
            return dict(cached_prices)

        fetched_prices = _match_fy_end_prices(closes, missing_targets)
        merged_prices = {**cached_prices, **fetched_prices}
        try:
            _write_fy_prices_disk(symbol, missing_targets, fetched_prices)
        except OSError:
            pass
        _put_fy_prices_mem(key, merged_prices, now)
        future.set_result(merged_prices)
        return dict(merged_prices)
    except Exception as exc:  # noqa: BLE001 - fail-soft: serve stale FY prices
        future.set_exception(exc)
        return {}
    finally:
        with _lock:
            _inflight.pop(inflight_key, None)
