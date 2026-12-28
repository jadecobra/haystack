"""SEC companyfacts fetch + FY annual US-GAAP mapping.

Prefer raw httpx to data.sec.gov companyfacts (cacheable JSON by CIK).
edgartools is optional for ticker→CIK; primary resolver uses company_tickers.json.
"""

from __future__ import annotations

import json
import logging
import math
import os
import sys
import threading
import time
from collections import OrderedDict, defaultdict
from collections.abc import Callable, Iterable, KeysView
from concurrent.futures import Future
from datetime import date, timedelta
from pathlib import Path
from statistics import median
from typing import Any, BinaryIO, NamedTuple

import httpx
import ijson

from app.metrics import StatementRow
from app.tags import TAG_PREFS

logger = logging.getLogger(__name__)

_SPLIT_RATIO_LO = 1.0 / 1.15
_SPLIT_RATIO_HI = 1.15
# Largest real splits are ~50:1 (CMG 2024). Outside this band is a unit-scale error.
_SPLIT_ABS_LO = 1.0 / 60.0
_SPLIT_ABS_HI = 60.0
# Cash-flow dividend below this fraction of declared common DPS × shares
# is not the common dividend (ARES financing line vs declared DPS).
_DPS_OVERRIDE_RATIO = 0.25
# One candidate year is a special or a suspension; two or more is a mislabel.
_DPS_OVERRIDE_MIN_YEARS = 2
# Cash-flow dividend above this multiple of declared common DPS × shares for
# the same FY also pays preferred dividends or specials the DPS tag does not
# cover (OXY, GE, BAC 2022/23, EOG 2022). Per year; no minimum count.
MAX_DIVIDEND_TO_DPS_SHARES_RATIO = 1.5
# Cash / (DPS × shares) in this band means the DPS tag holds one quarter's
# rate in an annual context (AIG 0.32, CEG 0.3525, AMAT 0.10 per year), not
# that cash is too high. The upper guard does not fire there.
QUARTERLY_RATE_RATIO_BAND = (3.0, 4.6)

# backend/.cache/companyfacts/{cik}.json
_CACHE_DIR = Path(__file__).resolve().parent.parent / ".cache" / "companyfacts"
_TICKERS_CACHE = (
    Path(__file__).resolve().parent.parent / ".cache" / "company_tickers.json"
)
_CACHE_TTL_S = 24 * 3600
_MAX_RPS = 8.0
_MIN_INTERVAL = 1.0 / _MAX_RPS

_lock = threading.Lock()
_rate_lock = threading.Lock()
_last_request_ts = 0.0
_MEM_CACHE_BYTES_ENV = "HAYSTACK_COMPANYFACTS_CACHE_MAX_BYTES"
# Cap estimated Python heap at 96 MiB on 512 MB hosts (#308).
_MEM_CACHE_DEFAULT_HEAP_BYTES = 96 * 1024 * 1024


# Measured on a 10.4 MB companyfacts file: parsing added 62 MB RSS while the
# getsizeof walk reported 40 MB (#402).
_PAYLOAD_RSS_FACTOR = 1.5

_MAX_LOADS_ENV = "HAYSTACK_COMPANYFACTS_MAX_LOADS"
_LOAD_WAIT_ENV = "HAYSTACK_COMPANYFACTS_LOAD_WAIT_S"
_DEFAULT_MAX_LOADS = 1
_DEFAULT_LOAD_WAIT_S = 15.0
_STATEMENTS_CACHE_MAX_ENTRIES = 2000


class CompanyfactsBusy(RuntimeError):
    """No load slot freed within the wait limit; the caller should retry later."""


_load_slots = threading.BoundedSemaphore(
    int(os.environ.get(_MAX_LOADS_ENV) or _DEFAULT_MAX_LOADS)
)


def _load_wait_s() -> float:
    return float(os.environ.get(_LOAD_WAIT_ENV) or _DEFAULT_LOAD_WAIT_S)


def _parse_mem_cache_max_bytes(raw: str | None) -> int:
    if raw is None or not raw.strip():
        return _MEM_CACHE_DEFAULT_HEAP_BYTES
    try:
        value = int(raw.strip())
    except ValueError as exc:
        raise ValueError(
            f"{_MEM_CACHE_BYTES_ENV} must be a non-negative integer, got {raw!r}"
        ) from exc
    if value < 0:
        raise ValueError(
            f"{_MEM_CACHE_BYTES_ENV} must be a non-negative integer, got {raw!r}"
        )
    return value


def _mem_cache_max_bytes() -> int:
    return _parse_mem_cache_max_bytes(os.environ.get(_MEM_CACHE_BYTES_ENV))


def _estimate_payload_bytes(payload: Any) -> int:
    total = 0
    seen: set[int] = set()
    stack: list[Any] = [payload]
    while stack:
        obj = stack.pop()
        if isinstance(obj, (dict, list, tuple, set, frozenset)):
            obj_id = id(obj)
            if obj_id in seen:
                continue
            seen.add(obj_id)
            total += sys.getsizeof(obj)
            if isinstance(obj, dict):
                stack.extend(obj.values())
            else:
                stack.extend(obj)
        else:
            total += sys.getsizeof(obj)
    return int(total * _PAYLOAD_RSS_FACTOR)


class _MemCacheEntry(NamedTuple):
    stored_at: float
    payload: dict[str, Any]
    size_bytes: int


class _CompanyfactsMemCache:
    def __init__(
        self,
        max_bytes: int | None = None,
        ttl_s: float = _CACHE_TTL_S,
        size_fn: Callable[[Any], int] = _estimate_payload_bytes,
    ) -> None:
        if max_bytes is not None and max_bytes < 0:
            raise ValueError(f"max_bytes must be >= 0, got {max_bytes}")
        self._fixed_max_bytes: int | None = max_bytes
        self.ttl_s = ttl_s
        self.size_fn = size_fn
        self._entries: OrderedDict[str, _MemCacheEntry] = OrderedDict()
        self._total_bytes = 0

    @property
    def max_bytes(self) -> int:
        if self._fixed_max_bytes is not None:
            return self._fixed_max_bytes
        return _mem_cache_max_bytes()

    @property
    def total_bytes(self) -> int:
        return self._total_bytes

    def __len__(self) -> int:
        return len(self._entries)

    def __contains__(self, key: object) -> bool:
        return key in self._entries

    def keys(self) -> KeysView[str]:
        return self._entries.keys()

    def measure(self, payload: Any) -> int:
        size_bytes = self.size_fn(payload)
        if size_bytes < 0:
            raise ValueError(f"size_bytes must be >= 0, got {size_bytes}")
        return size_bytes

    def _drop(self, key: str) -> None:
        entry = self._entries.pop(key, None)
        if entry is not None:
            self._total_bytes -= entry.size_bytes

    def _purge_expired(self, now: float) -> None:
        expired = [
            key
            for key, entry in self._entries.items()
            if now - entry.stored_at >= self.ttl_s
        ]
        for key in expired:
            self._drop(key)

    def _trim_to_budget(self, budget: int) -> None:
        while self._entries and self._total_bytes > budget:
            _oldest_key, oldest_entry = self._entries.popitem(last=False)
            self._total_bytes -= oldest_entry.size_bytes

    def get(self, key: str, now: float | None = None) -> dict[str, Any] | None:
        budget = self.max_bytes
        if budget == 0:
            self.clear()
            return None
        current = time.time() if now is None else now
        self._purge_expired(current)
        self._trim_to_budget(budget)
        entry = self._entries.get(key)
        if entry is None:
            return None
        self._entries.move_to_end(key)
        return entry.payload

    def put(
        self,
        key: str,
        payload: dict[str, Any],
        now: float | None = None,
        *,
        size_bytes: int | None = None,
    ) -> bool:
        if size_bytes is not None and size_bytes < 0:
            raise ValueError(f"size_bytes must be >= 0, got {size_bytes}")
        budget = self.max_bytes
        if budget == 0:
            self.clear()
            return False

        resolved_bytes = self.measure(payload) if size_bytes is None else size_bytes
        stored_at = time.time() if now is None else now
        self._purge_expired(stored_at)
        self._drop(key)

        if resolved_bytes > budget:
            self._trim_to_budget(budget)
            return False

        self._entries[key] = _MemCacheEntry(stored_at, payload, resolved_bytes)
        self._total_bytes += resolved_bytes
        self._trim_to_budget(budget)
        return True

    def clear(self) -> None:
        self._entries.clear()
        self._total_bytes = 0


_mem_cache = _CompanyfactsMemCache()
_statements_cache: OrderedDict[
    str, tuple[float, tuple[list[int], dict[int, StatementRow], str, str | None]]
] = OrderedDict()
_inflight: dict[str, Future] = {}
_ticker_map_inflight: Future[dict[str, str]] | None = None
_identity_set = False


# SEC fair access: User-Agent must name the requester and give a reachable
# contact email. longmuch.com has no MX, so the default uses the maintainer's
# public commit email. Env overrides still win (Render/CI may set them).
DEFAULT_SEC_USER_AGENT = "LongMuch Jacob Itegboje jakeitegsy@yahoo.com"


def sec_user_agent() -> str:
    return (
        os.environ.get("HAYSTACK_SEC_USER_AGENT", "").strip()
        or os.environ.get("EDGAR_IDENTITY", "").strip()
        or DEFAULT_SEC_USER_AGENT
    )


def _ensure_identity() -> None:
    global _identity_set
    if _identity_set:
        return
    ua = sec_user_agent()
    try:
        import edgar

        edgar.set_identity(ua)
    except Exception:  # noqa: BLE001, S110 - optional edgartools identity; absence is fine
        pass
    _identity_set = True


def _rate_gate() -> None:
    global _last_request_ts
    with _rate_lock:
        now = time.monotonic()
        wait = _MIN_INTERVAL - (now - _last_request_ts)
        if wait > 0:
            time.sleep(wait)
        _last_request_ts = time.monotonic()


def _http_get_json(url: str, *, timeout: float = 60.0) -> dict[str, Any]:
    _ensure_identity()
    _rate_gate()
    headers = {
        "User-Agent": sec_user_agent(),
        "Accept": "application/json",
        "Accept-Encoding": "gzip, deflate",
    }
    with httpx.Client(
        timeout=timeout, headers=headers, follow_redirects=True
    ) as client:
        resp = client.get(url)
        if resp.status_code == 404:
            raise ValueError("unknown ticker / no companyfacts")
        resp.raise_for_status()
        return resp.json()


def _normalize_cik(cik: str | int) -> str:
    return str(cik).lstrip("0") or "0"


def _cik_pad(cik: str | int) -> str:
    return f"{int(_normalize_cik(cik)):010d}"


def _load_ticker_map() -> dict[str, str]:
    """ticker upper -> CIK (no leading zeros required)."""
    global _ticker_map_inflight
    now = time.time()
    with _lock:
        if _TICKERS_CACHE.is_file():
            age = now - _TICKERS_CACHE.stat().st_mtime
            if age < _CACHE_TTL_S:
                try:
                    data = json.loads(_TICKERS_CACHE.read_text(encoding="utf-8"))
                    return {k: str(v) for k, v in data.items()}
                except (json.JSONDecodeError, OSError):
                    pass
        waiter = _ticker_map_inflight
        if waiter is None:
            future: Future[dict[str, str]] = Future()
            _ticker_map_inflight = future

    if waiter is not None:
        return dict(waiter.result())

    try:
        raw = _http_get_json("https://www.sec.gov/files/company_tickers.json")
        mapping: dict[str, str] = {}
        if isinstance(raw, dict):
            for row in raw.values():
                if not isinstance(row, dict):
                    continue
                t = str(row.get("ticker") or "").upper().strip()
                cik = row.get("cik_str")
                if t and cik is not None:
                    mapping[t] = str(cik)
        with _lock:
            _TICKERS_CACHE.parent.mkdir(parents=True, exist_ok=True)
            tmp = _TICKERS_CACHE.with_suffix(".tmp")
            tmp.write_text(json.dumps(mapping), encoding="utf-8")
            tmp.replace(_TICKERS_CACHE)
        future.set_result(mapping)
        return dict(mapping)
    except Exception as exc:
        future.set_exception(exc)
        raise
    finally:
        with _lock:
            if _ticker_map_inflight is future:
                _ticker_map_inflight = None


def resolve_cik(ticker: str) -> str:
    from app.tickers import ticker_candidates

    candidates = ticker_candidates(ticker)
    symbol = candidates[0] if candidates else ""
    mapping = _load_ticker_map()
    for candidate in candidates:
        if candidate in mapping:
            return _normalize_cik(mapping[candidate])
    # Optional edgartools fallback
    _ensure_identity()
    try:
        from edgar import Company

        co = Company(symbol)
        cik = getattr(co, "cik", None) or getattr(co, "CIK", None)
        if cik is not None:
            return _normalize_cik(cik)
    except Exception as exc:
        raise ValueError(f"unknown ticker / no CIK for {symbol}") from exc
    raise ValueError(f"unknown ticker / no CIK for {symbol}")


def _cache_path(cik: str) -> Path:
    return _CACHE_DIR / f"{_cik_pad(cik)}.json"


_KEEP_US_GAAP_TAGS: frozenset[str] = frozenset(
    tag for tags in TAG_PREFS.values() for tag in tags
) | frozenset(
    {
        "Goodwill",
        "IntangibleAssetsNetExcludingGoodwill",
        "PreferredStockValue",
    }
)
_FY_META_KEY = "_fy_meta"
_LATEST_FILED_KEY = "_latest_filed"


def _download_url_to_file(
    url: str, dest: Path, *, timeout: float = 60.0
) -> None:
    _ensure_identity()
    _rate_gate()
    headers = {
        "User-Agent": sec_user_agent(),
        "Accept": "application/json",
        "Accept-Encoding": "gzip, deflate",
    }
    try:
        with (
            httpx.Client(
                timeout=timeout, headers=headers, follow_redirects=True
            ) as client,
            client.stream("GET", url) as resp,
        ):
            if resp.status_code == 404:
                raise ValueError("unknown ticker / no companyfacts")
            resp.raise_for_status()
            with dest.open("wb") as out:
                for chunk in resp.iter_bytes(chunk_size=65536):
                    out.write(chunk)
    except Exception:
        dest.unlink(missing_ok=True)
        raise


def _parse_companyfacts_events(
    events: Iterable[tuple[str, Any]],
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    dei_out: dict[str, Any] = {}
    gaap_out: dict[str, Any] = {}

    dei_units: dict[str, list[dict[str, Any]]] = {}
    gaap_units: dict[str, list[dict[str, Any]]] = {}

    accn_fy: dict[str, int] = {}
    accn_form: dict[str, str] = {}
    end_counts: dict[str, dict[date, int]] = defaultdict(lambda: defaultdict(int))
    max_filed: date | None = None

    depth = 0
    top_key = ""
    ns = ""
    tag = ""
    node_key = ""
    unit_name = ""
    field_name = ""
    in_dei = False
    in_gaap = False
    is_core = False
    keep_entry_dict = False
    entry: dict[str, Any] | None = None

    f_fp: Any = None
    f_form: Any = None
    f_accn: Any = None
    f_start: Any = None
    f_end: Any = None
    f_filed: Any = None
    f_fy: Any = None

    for event, value in events:
        if event == "start_map":
            depth += 1
            if (
                depth == 7
                and top_key == "facts"
                and node_key == "units"
                and (in_dei or in_gaap)
            ):
                entry = {} if keep_entry_dict else None
                f_fp = f_form = f_accn = f_start = f_end = f_filed = f_fy = None
        elif event == "end_map":
            if (
                depth == 7
                and top_key == "facts"
                and node_key == "units"
            ):
                if in_dei and entry is not None:
                    dei_units.setdefault(unit_name, []).append(entry)
                elif in_gaap:
                    if isinstance(f_filed, str):
                        filed_date = _parse_iso_date(f_filed)
                        if filed_date is not None and (
                            max_filed is None or filed_date > max_filed
                        ):
                            max_filed = filed_date
                    if f_fp == "FY":
                        form_str = str(f_form or "")
                        if form_str.startswith("10-K"):
                            if f_accn:
                                accn_form.setdefault(f_accn, form_str.upper())
                            if f_accn and f_fy is not None:
                                start_d = _parse_iso_date(f_start)
                                end_d = _parse_iso_date(f_end)
                                if (
                                    start_d is not None
                                    and end_d is not None
                                    and 300 <= (end_d - start_d).days <= 380
                                ):
                                    filed_d = _parse_iso_date(f_filed)
                                    if filed_d is None or end_d <= filed_d:
                                        try:
                                            fy_int = int(f_fy)
                                        except (TypeError, ValueError):
                                            pass
                                        else:
                                            accn_fy.setdefault(f_accn, fy_int)
                                            end_counts[f_accn][end_d] += 1
                    if entry is not None:
                        fp_up = str(f_fp or "").upper()
                        form_up = str(f_form or "").upper()
                        if (fp_up == "FY" or "10-K" in form_up) and (
                            is_core or (unit_name == "shares" and not f_start)
                        ):
                            gaap_units.setdefault(unit_name, []).append(entry)
                entry = None
            elif depth == 4 and top_key == "facts":
                if in_dei and dei_units:
                    dei_out[tag] = {"units": dei_units}
                    dei_units = {}
                elif in_gaap and gaap_units:
                    gaap_out[tag] = {"units": gaap_units}
                    gaap_units = {}
            depth -= 1
        elif event == "start_array":
            depth += 1
        elif event == "end_array":
            depth -= 1
        elif event == "map_key":
            if depth == 1:
                top_key = value
            elif depth == 2 and top_key == "facts":
                ns = value
            elif depth == 3 and top_key == "facts":
                tag = value
                in_dei = (
                    ns == "dei" and tag == "EntityCommonStockSharesOutstanding"
                )
                in_gaap = ns == "us-gaap"
                is_core = in_gaap and (
                    tag in _KEEP_US_GAAP_TAGS or tag.startswith(_MATURITY_PREFIX)
                )
                dei_units = {}
                gaap_units = {}
            elif depth == 4 and top_key == "facts":
                node_key = value
            elif depth == 5 and top_key == "facts" and node_key == "units":
                unit_name = value
                keep_entry_dict = (
                    in_dei or is_core or (in_gaap and unit_name == "shares")
                )
            elif depth == 7 and top_key == "facts" and node_key == "units":
                field_name = value
        else:
            if depth == 1 and top_key in ("cik", "entityName"):
                out[top_key] = value
            elif (
                depth == 7
                and top_key == "facts"
                and node_key == "units"
                and (in_dei or in_gaap)
            ):
                if entry is not None:
                    entry[field_name] = value
                if in_gaap:
                    if field_name == "fp":
                        f_fp = value
                    elif field_name == "form":
                        f_form = value
                    elif field_name == "accn":
                        f_accn = value
                    elif field_name == "start":
                        f_start = value
                    elif field_name == "end":
                        f_end = value
                    elif field_name == "filed":
                        f_filed = value
                    elif field_name == "fy":
                        f_fy = value

    facts_out: dict[str, Any] = {}
    if gaap_out:
        facts_out["us-gaap"] = gaap_out
    if dei_out:
        facts_out["dei"] = dei_out
    out["facts"] = facts_out
    out[_FY_META_KEY] = {
        "accn_end": {
            a: _supported_annual_end(counts).isoformat()
            for a, counts in end_counts.items()
        },
        "accn_fy": accn_fy,
        "accn_form": accn_form,
    }
    out[_LATEST_FILED_KEY] = max_filed.isoformat() if max_filed is not None else None
    return out


def _stream_parse_companyfacts(stream: BinaryIO) -> dict[str, Any]:
    """Stream-parse SEC companyfacts JSON, keeping only tags and entries used."""
    start_pos = stream.tell() if stream.seekable() else None
    try:
        return _parse_companyfacts_events(ijson.basic_parse(stream, use_float=True))
    except ijson.IncompleteJSONError as exc:
        if start_pos is None or "integer overflow" not in str(exc).lower():
            raise
        stream.seek(start_pos)
        py_basic_parse = ijson.get_backend("python").basic_parse
        return _parse_companyfacts_events(py_basic_parse(stream, use_float=True))


def _read_disk_cache(cik: str) -> dict[str, Any] | None:
    path = _cache_path(cik)
    if not path.is_file():
        return None
    age = time.time() - path.stat().st_mtime
    if age > _CACHE_TTL_S:
        return None
    try:
        with path.open("rb") as f:
            return _stream_parse_companyfacts(f)
    except (ijson.JSONError, OSError, ValueError):
        return None


def _write_disk_cache(cik: str, payload: dict[str, Any]) -> None:
    if isinstance(payload, dict) and _FY_META_KEY in payload:
        return
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = _cache_path(cik)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    tmp.replace(path)


def _fetch_companyfacts_uncached(cik: str) -> dict[str, Any]:
    pad = _cik_pad(cik)
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{pad}.json"
    _CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = _cache_path(cik)
    tmp = path.with_suffix(".tmp")
    _download_url_to_file(url, tmp)
    tmp.replace(path)
    with path.open("rb") as f:
        return _stream_parse_companyfacts(f)


def clear_mem_cache() -> None:
    """Clear the in-memory companyfacts and statements caches."""
    with _lock:
        _mem_cache.clear()
        _statements_cache.clear()


def fetch_companyfacts(
    cik: str,
    *,
    meta: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Fetch companyfacts JSON with memory + disk cache and in-flight coalesce.

    When ``meta`` is provided, sets ``meta["cache_source"]`` to
    ``"mem"`` | ``"disk"`` | ``"network"`` without changing cache behavior.
    In-flight waiters inherit the leader's source.
    """
    key = _cik_pad(cik)
    now = time.time()
    with _lock:
        hit = _mem_cache.get(key, now)
        if hit is not None:
            if meta is not None:
                meta["cache_source"] = "mem"
            return hit
        fut = _inflight.get(key)
        if fut is not None:
            waiter = fut
        else:
            waiter = None
            future: Future = Future()
            _inflight[key] = future

    if waiter is not None:
        payload, source = waiter.result()
        if meta is not None:
            meta["cache_source"] = source
        return payload

    try:
        if not _load_slots.acquire(timeout=_load_wait_s()):
            raise CompanyfactsBusy(f"companyfacts load slots busy for {key}")
        try:
            disk = _read_disk_cache(key)
            if disk is not None:
                payload, source = disk, "disk"
            else:
                payload = _fetch_companyfacts_uncached(key)
                _write_disk_cache(key, payload)
                source = "network"
            cache = _mem_cache
            budget = cache.max_bytes
            size_bytes = cache.measure(payload) if budget > 0 else 0
            with _lock:
                if _mem_cache is cache:
                    _mem_cache.put(key, payload, size_bytes=size_bytes)
                else:
                    _mem_cache.put(key, payload)
        finally:
            _load_slots.release()
        future.set_result((payload, source))
        if meta is not None:
            meta["cache_source"] = source
        return payload
    except Exception as exc:
        future.set_exception(exc)
        raise
    finally:
        with _lock:
            _inflight.pop(key, None)


def _is_annual(entry: dict[str, Any]) -> bool:
    """True when ``entry`` is an annual FY / 10-K fact (pass 1 of the ladder).

    ``_series_for_tags`` uses two passes. Pass 1, this predicate: duration
    facts (both ``start`` and ``end``) must span 350–380 days inclusive.
    That window covers 52-week (364) and 53-week (371) fiscal years and
    rejects quarterly/YTD breakdown rows that SEC sometimes tags ``fp=FY``
    / ``form=10-K``. Instant facts (no ``start``) keep the FY/10-K check
    only. Unparseable dates are not annual.

    Pass 2 (flow series only, see ``_series_for_tags``) is separate: some
    filers never tag a 12-month fact and only put four quarterly durations
    on the 10-K. Those quarters fail this check on purpose. A lone quarter
    is never treated as annual here.
    """
    fp = str(entry.get("fp") or "").upper()
    form = str(entry.get("form") or "").upper()
    if fp != "FY" and "10-K" not in form:
        return False
    start = entry.get("start")
    end = entry.get("end")
    if start and end:
        try:
            days = (
                date.fromisoformat(str(end)[:10]) - date.fromisoformat(str(start)[:10])
            ).days
        except ValueError:
            return False
        return 350 <= days <= 380
    return True


def _unit_entries(
    fact_node: dict[str, Any], prefer_shares: bool = False
) -> list[dict[str, Any]]:
    units = fact_node.get("units") or {}
    if not isinstance(units, dict):
        return []
    if prefer_shares:
        for key in ("shares", "pure"):
            if key in units and isinstance(units[key], list):
                return list(units[key])
    # Prefer USD, then USD/shares variants, then first list
    for key in ("USD", "USD/shares", "USD/share"):
        if key in units and isinstance(units[key], list):
            return list(units[key])
    for key, vals in units.items():
        if isinstance(vals, list) and vals:
            if (
                prefer_shares
                and "share" not in key.lower()
                and key.lower() not in {"pure", "shares"}
            ):
                continue
            return list(vals)
    if prefer_shares:
        # fall back to any
        for vals in units.values():
            if isinstance(vals, list):
                return list(vals)
    return []


def _pick_annual_by_year(entries: list[dict[str, Any]]) -> dict[int, float]:
    """Pick one value per FY: FY/10-K annual facts, then latest filed/end.

    Duration facts for year Y are kept only when their ``end`` is within
    31 days of E(Y). E(Y) is the latest ``end`` among that tag's fy=Y
    FY/10-K facts whose duration is 80–380 days. Stubs shorter than 80
    days (a 1-day subsequent event, a predecessor stub) do not move E(Y).
    A prior-year comparative filed inside this 10-K stays on its own end
    date, so it does not become the value for Y when the current year has
    a longer fact (successor, quarter, or YTD) and no annual-duration fact
    of its own. If no duration candidate matches, Y is absent and the
    ladder falls through. Instant facts (no ``start``) are kept only when
    ``fiscal_year_label(end) == Y``, then resolved by max filed, then max end.
    """
    by_year: dict[int, list[tuple[str, str, float, dict[str, Any]]]] = {}
    for e in entries:
        if not isinstance(e, dict):
            continue
        if not _is_annual(e):
            continue
        fy = e.get("fy")
        if fy is None:
            continue
        try:
            year = int(fy)
        except (TypeError, ValueError):
            continue
        val = e.get("val")
        if val is None:
            continue
        try:
            num = float(val)
        except (TypeError, ValueError):
            continue
        filed = str(e.get("filed") or "")
        end = str(e.get("end") or "")
        by_year.setdefault(year, []).append((filed, end, num, e))
    out: dict[int, float] = {}
    short_stub_years: set[int] = set()
    for year, candidates in by_year.items():
        anchor, anchor_days = _anchor_end_for_year(entries, year)
        if anchor_days is not None and anchor_days < 300:
            short_stub_years.add(year)
        eligible = [
            item
            for item in candidates
            if _duration_end_matches_anchor(item[3], anchor)
            and (
                bool(item[3].get("start"))
                or (
                    (end_date := _parse_iso_date(item[3].get("end"))) is not None
                    and fiscal_year_label(end_date) == year
                )
            )
        ]
        if not eligible:
            continue
        eligible.sort(key=lambda t: (t[0], t[1]), reverse=True)
        out[year] = eligible[0][2]
    # A post-merger 10-K can tag predecessor full years with the stub year's
    # fy (SKYD). The stub is E(Y), so those full years miss the 31-day
    # window. Keep each one under its own period-end label. A quarter or a
    # 300-day successor still blocks that (LHX, EXE): only a stub under 300
    # days releases the full year.
    if short_stub_years:
        released: dict[int, tuple[str, str, float]] = {}
        for year in short_stub_years:
            for filed, end_text, num, entry in by_year.get(year, ()):
                days = _duration_days(entry)
                if days is None or not (350 <= days <= 380):
                    continue
                end_date = _parse_iso_date(entry.get("end"))
                if end_date is None:
                    continue
                label = fiscal_year_label(end_date)
                if label in out:
                    continue
                current = released.get(label)
                if current is None or (filed, end_text) > (current[0], current[1]):
                    released[label] = (filed, end_text, num)
        for label, (_filed, _end_text, num) in released.items():
            out[label] = num
    return out


def _later_10k_comparatives(entries: list[dict[str, Any]]) -> dict[int, float]:
    """Prior-year columns that only appear inside a later 10-K.

    The earliest later filing wins. Inside that filing, the latest ``filed``
    then ``end`` wins. Same selection as the share comparative backfill.
    """
    grouped: dict[int, list[tuple[int, str, str, float]]] = defaultdict(list)
    for entry in entries:
        if not isinstance(entry, dict) or not _is_annual(entry):
            continue
        fy = entry.get("fy")
        if fy is None:
            continue
        try:
            filing_year = int(fy)
        except (TypeError, ValueError):
            continue
        end_date = _parse_iso_date(entry.get("end"))
        if end_date is None:
            continue
        label = fiscal_year_label(end_date)
        if label >= filing_year:
            continue
        val = entry.get("val")
        if val is None:
            continue
        try:
            num = float(val)
        except (TypeError, ValueError):
            continue
        grouped[label].append(
            (filing_year, str(entry.get("filed") or ""), str(entry.get("end") or ""), num)
        )
    out: dict[int, float] = {}
    for label, items in grouped.items():
        next_fy = min(item[0] for item in items)
        chosen = [item for item in items if item[0] == next_fy]
        chosen.sort(key=lambda item: (item[1], item[2]), reverse=True)
        out[label] = chosen[0][3]
    return out


def _fy_or_10k(entry: dict[str, Any]) -> bool:
    fp = str(entry.get("fp") or "").upper()
    form = str(entry.get("form") or "").upper()
    return fp == "FY" or "10-K" in form


def _parse_iso_date(value: Any) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


# Facts at least this long can set E(Y). Shorter stubs (predecessor
# periods, 1-day subsequent events) do not.
_ANCHOR_MIN_DAYS = 80
# Inclusive top of the annual window used by ``_is_annual``.
_ANCHOR_MAX_DAYS = 380
# A current-year annual fact may end a few days off the anchor (52/53-week).
_END_ALIGN_DAYS = 31


def _duration_days(entry: dict[str, Any]) -> int | None:
    start = _parse_iso_date(entry.get("start"))
    end = _parse_iso_date(entry.get("end"))
    if start is None or end is None:
        return None
    return (end - start).days


def _anchor_end_for_year(entries: list[dict[str, Any]], year: int) -> tuple[date | None, int | None]:
    """E(Y): latest end of fy=Y FY/10-K facts spanning 80–380 days.

    Ignores instants and stubs shorter than 80 days. Returns None when no
    such fact exists.
    """
    latest: date | None = None
    latest_days: int | None = None
    for entry in entries:
        if not isinstance(entry, dict) or not _fy_or_10k(entry):
            continue
        fy = entry.get("fy")
        if fy is None:
            continue
        try:
            if int(fy) != year:
                continue
        except (TypeError, ValueError):
            continue
        days = _duration_days(entry)
        if days is None or not (_ANCHOR_MIN_DAYS <= days <= _ANCHOR_MAX_DAYS):
            continue
        end = _parse_iso_date(entry.get("end"))
        if end is None:
            continue
        if latest is None or end > latest:
            latest = end
            latest_days = days
    return latest, latest_days


def _duration_end_matches_anchor(entry: dict[str, Any], anchor: date | None) -> bool:
    """Instant facts pass. Duration facts must end within 31 days of E(Y)."""
    if not entry.get("start"):
        return True
    if anchor is None:
        return False
    end = _parse_iso_date(entry.get("end"))
    if end is None:
        return False
    return abs((end - anchor).days) <= _END_ALIGN_DAYS


def _best_four_quarter_chain(
    periods: list[tuple[date, date, float]],
) -> tuple[date, float] | None:
    """Latest-ending chain of exactly four contiguous 80–100 day facts.

    Each next start is the previous end or the next day. The chain's span
    (first start through last end) must be 350–380 days. Returns
    ``(end, sum)`` or None.
    """
    quarters = [
        (start, end, val)
        for start, end, val in periods
        if 80 <= (end - start).days <= 100
    ]
    by_start: dict[date, list[tuple[date, date, float]]] = defaultdict(list)
    for period in quarters:
        by_start[period[0]].append(period)

    best: tuple[date, float] | None = None

    def consider(chain: list[tuple[date, date, float]]) -> None:
        nonlocal best
        span = (chain[-1][1] - chain[0][0]).days
        if not (350 <= span <= 380):
            return
        end = chain[-1][1]
        total = sum(part[2] for part in chain)
        if best is None or end > best[0]:
            best = (end, total)

    def extend(
        chain: list[tuple[date, date, float]],
        used: set[tuple[date, date]],
    ) -> None:
        if len(chain) == 4:
            consider(chain)
            return
        prev_end = chain[-1][1]
        for start in (prev_end, prev_end + timedelta(days=1)):
            for nxt in by_start.get(start, ()):
                ident = (nxt[0], nxt[1])
                if ident in used:
                    continue
                used.add(ident)
                extend(chain + [nxt], used)
                used.remove(ident)

    for period in quarters:
        extend([period], {(period[0], period[1])})
    return best


def _sum_contiguous_fy_quarters(entries: list[dict[str, Any]]) -> dict[int, float]:
    """Sum a four-quarter FY/10-K chain per year. No annual-duration check.

    Facts are grouped by ``filed``. Within a filing the chain with the
    latest end wins; across filings the latest ``filed`` wins. The chain's
    last end must fall within 31 days of E(Y), the same anchor as
    ``_pick_annual_by_year`` (latest end among fy=Y FY/10-K facts of
    80–380 days). A prior-year quarter chain tagged with the current fy
    does not fill Y when a longer current-year fact sets a later anchor.
    Fewer than four contiguous quarters yields nothing for that year.
    """
    by_year: dict[int, dict[str, dict[tuple[date, date], float]]] = {}
    for entry in entries:
        if not isinstance(entry, dict) or not _fy_or_10k(entry):
            continue
        fy = entry.get("fy")
        if fy is None:
            continue
        try:
            year = int(fy)
        except (TypeError, ValueError):
            continue
        start = _parse_iso_date(entry.get("start"))
        end = _parse_iso_date(entry.get("end"))
        if start is None or end is None:
            continue
        val = entry.get("val")
        if val is None:
            continue
        try:
            num = float(val)
        except (TypeError, ValueError):
            continue
        filed = str(entry.get("filed") or "")
        periods = by_year.setdefault(year, {}).setdefault(filed, {})
        periods.setdefault((start, end), num)

    out: dict[int, float] = {}
    for year, filings in by_year.items():
        anchor, _anchor_days = _anchor_end_for_year(entries, year)
        best_key: tuple[str, str] | None = None
        best_sum: float | None = None
        for filed, period_map in filings.items():
            quarter_periods = [(start, end, val) for (start, end), val in period_map.items()]
            chain = _best_four_quarter_chain(quarter_periods)
            if chain is None:
                continue
            end, total = chain
            if anchor is None or abs((end - anchor).days) > _END_ALIGN_DAYS:
                continue
            key = (filed, end.isoformat())
            if best_key is None or key > best_key:
                best_key = key
                best_sum = total
        if best_sum is not None:
            out[year] = best_sum
    return out


def _short_context_annual_by_year(
    entries: list[dict[str, Any]],
    prior: dict[int, float],
    years: set[int],
) -> dict[int, float]:
    """Last-resort FY value from an ~90-day 10-K stub plus a nine-month YTD.

    Some filers never emit a 12-month fact or a four-quarter chain. LHX
    FY2025 (#29) tags full-year revenue $21.865B on a 90-day context
    (2025-10-04 -> 2026-01-02, ``fp=FY`` / 10-K) and a nine-month YTD of
    $16.217B on the Q3 10-Q (2025-01-04 -> 2025-10-03). A prior-year
    comparative on that same 10-K (2024-09-28 -> 2025-01-03, fy tagged
    2025) must not fill 2025.

    For each requested year Y, accept fact ``c`` when all of these hold:

    1. ``c`` is ``fp=FY`` or 10-K, ``fy == Y``, has start and end, and
       lasts 80–100 days.
    2. ``c``'s end is within ``_END_ALIGN_DAYS`` of E(Y).
    3. The same tag has a fact of any form/fp lasting 250–290 days whose
       end is 0–7 days before ``c``'s start, and ``c.val`` is strictly
       greater than the largest such YTD (a full year exceeds its first
       nine months; a lone Q4 does not).
    4. ``prior[Y-1]`` exists and ``2/3 <= c.val / prior[Y-1] <= 3/2``.

    Several qualifiers: latest ``filed``, then latest end.
    """
    out: dict[int, float] = {}
    if not years:
        return out
    parsed: list[tuple[dict[str, Any], date, date, int, float, str]] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        start = _parse_iso_date(entry.get("start"))
        end = _parse_iso_date(entry.get("end"))
        if start is None or end is None:
            continue
        days = (end - start).days
        val = entry.get("val")
        if val is None:
            continue
        try:
            num = float(val)
        except (TypeError, ValueError):
            continue
        parsed.append((entry, start, end, days, num, str(entry.get("filed") or "")))

    for year in years:
        anchor, _anchor_days = _anchor_end_for_year(entries, year)
        if anchor is None:
            continue
        prev = prior.get(year - 1)
        if prev is None or prev == 0:
            continue
        best: tuple[str, str, float] | None = None
        for entry, start, end, days, num, filed in parsed:
            if not _fy_or_10k(entry) or not (80 <= days <= 100):
                continue
            fy = entry.get("fy")
            if fy is None:
                continue
            try:
                if int(fy) != year:
                    continue
            except (TypeError, ValueError):
                continue
            if abs((end - anchor).days) > _END_ALIGN_DAYS:
                continue
            ytd = [
                yval
                for _e, ystart, yend, ydays, yval, _filed in parsed
                if 250 <= ydays <= 290 and 0 <= (start - yend).days <= 7
            ]
            if not ytd or not num > max(ytd):
                continue
            ratio = num / prev
            if not (2 / 3 <= ratio <= 3 / 2):
                continue
            key = (filed, end.isoformat())
            if best is None or (key[0], key[1]) > (best[0], best[1]):
                best = (filed, end.isoformat(), num)
        if best is not None:
            out[year] = best[2]
    return out


def _series_for_tags(
    us_gaap: dict[str, Any],
    tags: list[str],
    *,
    prefer_shares: bool = False,
    short_context_annual: bool = False,
    later_comparative: bool = False,
    reject: Callable[[int, float], bool] | None = None,
    source: dict[int, str] | None = None,
) -> dict[int, float]:
    """Per-year ladder. First tag that fills a year wins.

    ``reject``, when given, receives ``(year, value)`` before a value is
    stored. A flagged pair never fills that year, in pass 1 (annual), pass 2
    (quarter chain), or pass 3. The walk continues to later steps and later
    tags for that year. Default ``None`` leaves the ladder unchanged (issue
    #31: a $0 ``PaymentsOfDividends`` must not block a later common-stock
    tag when aligned declared DPS is positive).


    Walk the ladder one tag at a time. For each tag, take its annual values
    first (``_pick_annual_by_year``): a 12-month duration (350–380 days) or
    an instant fact, both ``fp=FY`` or 10-K. Then — only for flow series
    (``prefer_shares`` is false) — fill years that tag still lacks from its
    four-quarter chain sums (``_sum_contiguous_fy_quarters``). The next tag
    runs only after both of those steps, and only fills years still empty.
    An earlier tag's quarter chain therefore beats a later tag's annual
    (ARES 2025 #28: ``PaymentsOfDividends`` four 10-K quarters sum to
    $84.569M, while the later ``Dividends`` equity-statement annual,
    including NCI distributions, is $2.6B). Within one tag an annual still
    beats its own quarter chain. Earlier tags only fill years they actually
    have; later tags fill the rest (a stale Revenues FY2018 does not block
    RevenueFromContractWithCustomer… for 2020+). ``prefer_shares`` is
    annual-only and never sums.

    Pass 3 (revenue only). After every tag's annual and quarter-chain walk,
    ``short_context_annual`` (default false; ``map_companyfacts_to_statements``
    sets it only for revenue) fills years still empty via
    ``_short_context_annual_by_year``. Tags are tried in ladder order; the
    first accepted value wins. A ~90-day FY/10-K stub counts only when a
    same-tag nine-month YTD ends just before it, the stub exceeds that YTD,
    and the value stays inside 2/3–3/2 of the already-resolved prior year
    (LHX FY2025 #29). Other series leave the flag off, so a lone quarter
    stays absent.

    A chain is exactly four non-overlapping contiguous ``fp=FY`` / 10-K
    duration facts for that tag, grouped by ``filed`` (each 80–100 days;
    each next start is the previous end or the next day; first start through
    last end is 350–380 days). The chain's last end must be within 31 days
    of E(Y) (see ``_pick_annual_by_year``). The chain with the latest end
    wins; if several filings qualify, the latest ``filed`` wins. A lone
    quarter is never accepted. Some filers only tag the quarterly breakdown
    inside the 10-K and never emit a 12-month fact (AAPL FY2012
    PaymentsOfDividends is four quarters whose last one equals the full-year
    dividend). Share counts are averages (``prefer_shares`` /
    ``split_adjusted_shares``) and are never summed.
    """
    out: dict[int, float] = {}
    won: dict[int, str] = {}
    cached: list[tuple[str, list[dict[str, Any]]]] = []

    def _take(year: int, val: float, tag: str) -> None:
        if year in out or (reject is not None and reject(year, val)):
            return
        out[year] = val
        won[year] = tag

    for tag in tags:
        node = us_gaap.get(tag)
        if not isinstance(node, dict):
            continue
        entries = _unit_entries(node, prefer_shares=prefer_shares)
        cached.append((tag, entries))
        for year, val in _pick_annual_by_year(entries).items():
            _take(year, val, tag)
        if prefer_shares:
            continue
        for year, val in _sum_contiguous_fy_quarters(entries).items():
            _take(year, val, tag)
    if short_context_annual:
        pending: set[int] = set()
        for _tag, entries in cached:
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                fy = entry.get("fy")
                if fy is None:
                    continue
                try:
                    year = int(fy)
                except (TypeError, ValueError):
                    continue
                if year not in out:
                    pending.add(year)
        for tag, entries in cached:
            if not pending:
                break
            found = _short_context_annual_by_year(entries, out, pending)
            for year, val in found.items():
                before = year in out
                _take(year, val, tag)
                if not before and year in out:
                    pending.discard(year)
    if later_comparative:
        for tag, entries in cached:
            for year, val in _later_10k_comparatives(entries).items():
                _take(year, val, tag)
    if source is not None:
        source.update(won)
    return out


def _period_key(entry: dict[str, Any]) -> tuple[Any, Any]:
    """Duration facts: (start, end); instant facts (e.g. shares outstanding): (None, end)."""
    return (entry.get("start"), entry.get("end"))


def _positive_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if num <= 0:
        return None
    return num


def _median_by_filed(rows: list[tuple[str, float]]) -> list[tuple[str, float]]:
    """One value per filing date; median when that filing repeats the period."""
    by_filed: dict[str, list[float]] = defaultdict(list)
    for filed, val in rows:
        if filed:
            by_filed[filed].append(val)
    return [
        (filed, median(vals) if len(vals) > 1 else vals[0])
        for filed, vals in by_filed.items()
    ]


class _BasisJump:
    """A basis change that happened after filing ``lo`` and by filing ``hi``."""

    __slots__ = ("hi", "lo", "ratio")

    def __init__(self, lo: str, hi: str, ratio: float) -> None:
        self.lo = lo
        self.hi = hi
        self.ratio = ratio


def _ratio_in_band(ratio: float, target: float = 1.0) -> bool:
    """True when ``ratio`` is within the 1.15 band of ``target``."""
    if ratio <= 0 or target <= 0:
        return False
    rel = ratio / target
    return _SPLIT_RATIO_LO <= rel <= _SPLIT_RATIO_HI


def _filed_span_days(prev: str, new: str) -> int:
    """Calendar days from ``prev`` to ``new``. Unparseable dates sort last."""
    try:
        return (date.fromisoformat(new[:10]) - date.fromisoformat(prev[:10])).days
    except ValueError:
        return 10**9


def _jump_intervals_intersect(lo: str, hi: str, prev: str, new: str) -> bool:
    """(lo, hi] intersects (prev, new]."""
    return lo < new and prev < hi


def _scale_kept_chain(rows: list[tuple[str, float]]) -> list[tuple[str, float]]:
    """Filed-order chain with unit-scale errors dropped.

    One median value per filed date. Walk that order and compare each value
    to the previous kept value. A ratio below 1/60 is a shrink-scale error
    (CPRT FY2012 filed 131428000, then 131428) and is dropped; the next filing
    is compared to the last kept value, not to the dropped one. A ratio above
    60 is not a split. It starts a candidate larger scale, because early
    filings are sometimes in thousands and a later filing restates in units
    (NVDA; CPRT FY2014). A second filing on that scale confirms it. If a later
    filing returns to the abandoned scale first, the candidate was a glitch
    and is dropped. Consecutive kept pairs stay inside [1/60, 60].
    """
    kept: list[tuple[str, float]] = []
    abandoned: list[tuple[str, float]] | None = None
    for filed, val in sorted(_median_by_filed(rows)):
        if val <= 0:
            continue
        if not kept:
            kept.append((filed, val))
            continue
        prev_filed, prev_val = kept[-1]
        if not prev_filed < filed or prev_val <= 0:
            continue
        ratio = val / prev_val
        if _SPLIT_ABS_LO <= ratio <= _SPLIT_ABS_HI:
            kept.append((filed, val))
            if len(kept) >= 2:
                abandoned = None
            continue
        if abandoned:
            a_filed, a_val = abandoned[-1]
            if (
                a_val > 0
                and a_filed < filed
                and _SPLIT_ABS_LO <= (val / a_val) <= _SPLIT_ABS_HI
            ):
                kept = [*abandoned, (filed, val)]
                abandoned = None
                continue
        if ratio > _SPLIT_ABS_HI:
            abandoned = kept
            kept = [(filed, val)]
            continue
    return kept


def _collect_basis_pairs(
    entries: list[dict[str, Any]],
) -> tuple[list[tuple[str, str, float]], list[tuple[str, str]]]:
    """Consecutive kept pairs per period: events and same-basis pairs.

    The chain drops shrinks below 1/60 of the previous kept value and does not
    emit a pair across a larger-scale adoption. A remaining pair is same-basis
    inside the 1.15 band, otherwise an event.
    """
    by_period: dict[tuple[Any, Any], list[tuple[str, float]]] = defaultdict(list)
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        val = _positive_float(entry.get("val"))
        if val is None:
            continue
        filed = str(entry.get("filed") or "")
        if not filed:
            continue
        by_period[_period_key(entry)].append((filed, val))

    events: list[tuple[str, str, float]] = []
    same_basis: list[tuple[str, str]] = []
    for rows in by_period.values():
        filed_vals = _scale_kept_chain(rows)
        for i in range(1, len(filed_vals)):
            prev, v_prev = filed_vals[i - 1]
            new, v_new = filed_vals[i]
            if v_prev <= 0 or not prev < new:
                continue
            ratio = v_new / v_prev
            if _ratio_in_band(ratio):
                same_basis.append((prev, new))
                continue
            events.append((prev, new, ratio))
    return events, same_basis


def _subset_products_matching(
    intersecting: list[_BasisJump],
    contained: list[_BasisJump],
    ratio: float,
) -> list[list[_BasisJump]]:
    """Subsets of ``intersecting`` that contain ``contained`` and match ``ratio``.

    ``|intersecting| > 10`` does not enumerate: the only candidate is the full set.
    """
    if len(intersecting) > 10:
        product = (
            math.prod(jump.ratio for jump in intersecting) if intersecting else 1.0
        )
        if _ratio_in_band(product, ratio):
            return [list(intersecting)]
        return []

    contained_ids = {id(jump) for jump in contained}
    extras = [jump for jump in intersecting if id(jump) not in contained_ids]
    base = math.prod(jump.ratio for jump in contained) if contained else 1.0
    matches: list[list[_BasisJump]] = []
    n_extra = len(extras)
    for mask in range(1 << n_extra):
        chosen = list(contained)
        product = base
        for bit in range(n_extra):
            if mask & (1 << bit):
                chosen.append(extras[bit])
                product *= extras[bit].ratio
        if _ratio_in_band(product, ratio):
            matches.append(chosen)
            if len(matches) > 1:
                break
    return matches


def _basis_jumps(
    events: list[tuple[str, str, float]],
    same_basis: list[tuple[str, str]],
) -> list[_BasisJump]:
    """Basis-jump intervals from split events, then same-basis narrowing."""
    ordered = sorted(
        events,
        key=lambda item: (
            abs(math.log(item[2])),
            _filed_span_days(item[0], item[1]),
            item[0],
            item[1],
        ),
    )
    jumps: list[_BasisJump] = []
    for prev, new, ratio in ordered:
        intersecting = [
            jump
            for jump in jumps
            if _jump_intervals_intersect(jump.lo, jump.hi, prev, new)
        ]
        contained = [
            jump for jump in intersecting if prev <= jump.lo and jump.hi <= new
        ]
        matches = _subset_products_matching(intersecting, contained, ratio)
        if len(matches) == 1:
            for jump in matches[0]:
                lo = max(jump.lo, prev)
                hi = min(jump.hi, new)
                if lo < hi:
                    jump.lo = lo
                    jump.hi = hi
            continue
        if len(matches) > 1:
            continue
        contained_prod = (
            math.prod(jump.ratio for jump in contained) if contained else 1.0
        )
        residual = ratio / contained_prod
        if _ratio_in_band(residual):
            continue
        if prev < new:
            jumps.append(_BasisJump(prev, new, residual))

    for _pass in range(3):
        changed = False
        for jump in jumps:
            for prev, new in same_basis:
                if prev <= jump.lo < new < jump.hi:
                    jump.lo = new
                    changed = True
                elif jump.lo < prev < jump.hi <= new:
                    jump.hi = prev
                    changed = True
        if not changed:
            break
    return jumps


def _split_adjusted_shares_for_tag(
    entries: list[dict[str, Any]],
    *,
    basis_dates: dict[int, date] | None = None,
    comparative_out: dict[int, float] | None = None,
    comparative_basis_dates: dict[int, date] | None = None,
) -> dict[int, float]:
    """Split-adjust one share tag's annual series (steps a, b, c, e for a single tag)."""
    annual: list[dict[str, Any]] = []
    for entry in entries:
        if not isinstance(entry, dict) or not _is_annual(entry):
            continue
        if entry.get("fy") is None:
            continue
        if _positive_float(entry.get("val")) is None:
            continue
        try:
            int(entry["fy"])
        except (TypeError, ValueError):
            continue
        annual.append(entry)
    if not annual:
        return {}

    by_period: dict[tuple[Any, Any], list[tuple[str, float]]] = defaultdict(list)
    for entry in annual:
        val = _positive_float(entry.get("val"))
        if val is None:
            continue
        filed = str(entry.get("filed") or "")
        by_period[_period_key(entry)].append((filed, val))

    # (c) Basis-jump intervals from every positive fact on this tag.
    events, same_basis = _collect_basis_pairs(entries)
    jumps = _basis_jumps(events, same_basis)

    # (a) Period identity: same fy pick as _pick_annual_by_year (max filed, then max end).
    # Duration candidates must end within 31 days of E(Y); instants do not.
    by_fy: dict[int, list[tuple[str, str, dict[str, Any]]]] = defaultdict(list)
    for entry in annual:
        year = int(entry["fy"])
        filed = str(entry.get("filed") or "")
        end = str(entry.get("end") or "")
        by_fy[year].append((filed, end, entry))

    out: dict[int, float] = {}

    def _record(
        target_year: int,
        chosen: dict[str, Any],
        *,
        target_out: dict[int, float] = out,
        target_basis: dict[int, date] | None = basis_dates,
    ) -> None:
        rows = by_period.get(_period_key(chosen)) or []
        kept = _scale_kept_chain(rows)
        if not kept:
            return
        # (b) Latest kept restatement for that exact period key (any fy).
        latest_filed, latest_val = kept[-1]
        if latest_val <= 0:
            return
        factor = 1.0
        applied_his: list[str] = []
        for jump in jumps:
            if latest_filed < jump.hi:
                factor *= jump.ratio
                applied_his.append(jump.hi)
        adjusted = latest_val * factor
        if adjusted > 0:
            target_out[target_year] = adjusted
            if target_basis is not None:
                basis_str = max([latest_filed, *applied_his])
                parsed = _parse_iso_date(basis_str)
                if parsed is not None:
                    target_basis[target_year] = parsed

    for year, candidates in by_fy.items():
        anchor, _anchor_days = _anchor_end_for_year(entries, year)
        eligible = [
            item for item in candidates if _duration_end_matches_anchor(item[2], anchor)
        ]
        if not eligible:
            continue
        eligible.sort(key=lambda t: (t[0], t[1]), reverse=True)
        _record(year, eligible[0][2])
    # Same stub release as _pick_annual_by_year: a full-year share count
    # tagged with the stub year still belongs to its period-end label.
    short_stub_years = set()
    for year in by_fy:
        _anchor, anchor_days = _anchor_end_for_year(entries, year)
        if anchor_days is not None and anchor_days < 300:
            short_stub_years.add(year)
    if short_stub_years:
        released: dict[int, tuple[str, str, dict[str, Any]]] = {}
        for year in short_stub_years:
            for filed, end_text, entry in by_fy.get(year, ()):
                days = _duration_days(entry)
                if days is None or not (350 <= days <= 380):
                    continue
                end_date = _parse_iso_date(entry.get("end"))
                if end_date is None:
                    continue
                label = fiscal_year_label(end_date)
                if label in out:
                    continue
                current = released.get(label)
                if current is None or (filed, end_text) > (current[0], current[1]):
                    released[label] = (filed, end_text, entry)
        for label, (_filed, _end_text, chosen) in released.items():
            _record(label, chosen)
    if comparative_out is not None:
        comparatives: dict[int, list[tuple[int, str, str, dict[str, Any]]]] = defaultdict(list)
        for entry in annual:
            fy = int(entry["fy"])
            end_date = _parse_iso_date(entry.get("end"))
            if end_date is None:
                continue
            label = fiscal_year_label(end_date)
            if label >= fy:
                continue
            filed = str(entry.get("filed") or "")
            end = str(entry.get("end") or "")
            comparatives[label].append((fy, filed, end, entry))
        for label, items in comparatives.items():
            if label in out:
                continue
            next_fy = min(t[0] for t in items)
            next_items = [t for t in items if t[0] == next_fy]
            next_items.sort(key=lambda t: (t[1], t[2]), reverse=True)
            _record(
                label,
                next_items[0][3],
                target_out=comparative_out,
                target_basis=comparative_basis_dates,
            )
    return out


# A share fact whose ratio to its own filing's cover-page share count is
# within this many decades (~3.2x) of 10^(3k), k != 0, is a missing (or
# doubled) thousands/millions scale. Real splits (2-50x) never land there;
# a ~100x typo (FITB's 2010 nine-month 8,000,000) does not either.
_SHARE_SCALE_TOLERANCE_DECADES = 0.5
# The rescaled fact must also land within this band of the same tag's nearest
# (by period end) on-scale fact. Cover counts are themselves sometimes
# mis-scaled (PKG's Q1 2023 10-Q cover: 89,932,185,000), so the cover ratio
# alone is not enough. 4x leaves room for a typical split between the facts.
_SHARE_SCALE_CONTINUITY_BAND = (1.0 / 4.0, 4.0)


def _cover_shares_by_accn(dei: dict[str, Any]) -> dict[str, float]:
    """Max ``dei:EntityCommonStockSharesOutstanding`` per accession (units)."""
    node = (
        dei.get("EntityCommonStockSharesOutstanding") if isinstance(dei, dict) else None
    )
    out: dict[str, float] = {}
    if not isinstance(node, dict):
        return out
    for entry in _unit_entries(node, prefer_shares=True):
        if not isinstance(entry, dict):
            continue
        accn = entry.get("accn")
        raw_val = entry.get("val")
        if raw_val is None:
            continue
        try:
            val = float(raw_val)
        except (TypeError, ValueError):
            continue
        if accn and val > 0:
            out[accn] = max(out.get(accn, 0.0), val)
    return out


def _share_scale_exponent(val: float, cover: float) -> int:
    """k such that ``val`` is ~10^(3k) times ``cover``; 0 when on the same scale."""
    if val <= 0 or cover <= 0:
        return 0
    decades = math.log10(val / cover)
    k = round(decades / 3)
    if k != 0 and abs(decades - 3 * k) <= _SHARE_SCALE_TOLERANCE_DECADES:
        return k
    return 0


def rescale_share_facts(companyfacts: dict[str, Any]) -> dict[str, Any]:
    """us-gaap facts with thousand/million-scale share errors corrected (#34).

    Some filings tag share counts without their scale. MCD's FY2023-FY2025
    10-Ks tag weighted diluted shares as 732.3 (millions) while the same
    filing's cover page reports 722,051,488 shares. COP FY2012-FY2019 and EG
    FY2012-FY2019 used thousands; COP FY2010-FY2011 tagged 1000x too large.

    Anchor: the cover-page ``dei:EntityCommonStockSharesOutstanding`` of the
    same accession, always in units. For each fact on a ``TAG_PREFS["shares"]``
    tag (plus ``WeightedAverageNumberOfSharesOutstandingBasic``), k is the
    nearest multiple of three decades in val / cover. When k != 0 and the
    ratio is within ``_SHARE_SCALE_TOLERANCE_DECADES`` of 10^(3k), the fact
    is divided by 10^(3k), but only when the result is within
    ``_SHARE_SCALE_CONTINUITY_BAND`` of the tag's nearest on-scale fact, so
    the series stays continuous and a mis-scaled cover count (PKG, QCOM
    10-Qs) cannot move a correct fact. A tag is corrected only when at least
    one of its filings is already on the cover scale (k == 0), so a filer that always
    reports in a different unit (BRK class-A equivalents vs class-B cover
    count) is left alone. A fact whose filing has no cover count is scaled
    against the nearest cover-verified on-scale fact of the same tag instead
    (same 10^(3k) test). Runs before ``split_adjusted_shares``; real splits (2-50x)
    never reach the 1000x band, so the #20 split logic is unaffected.
    """
    facts = companyfacts.get("facts") or {}
    us_gaap = facts.get("us-gaap") or {}
    cover = _cover_shares_by_accn(facts.get("dei") or {})
    if not cover or not isinstance(us_gaap, dict):
        return us_gaap
    # A 10-Q sometimes tags the cover count as 1000 when the shares are
    # unknown. That placeholder must not set the scale once a real cover
    # count (millions of shares) exists, or an uncovered 10-K is divided
    # down to hundreds of shares (SKYD).
    if any(v >= 1_000_000 for v in cover.values()):
        cover = {accn: val for accn, val in cover.items() if val >= 10_000}
        if not cover:
            return us_gaap
    out = dict(us_gaap)
    tags = list(
        dict.fromkeys(
            [*TAG_PREFS["shares"], "WeightedAverageNumberOfSharesOutstandingBasic"]
        )
    )

    def _nearest_ref(refs: list[tuple[date, float]], target: date) -> float:
        return min(refs, key=lambda item: abs((item[0] - target).days))[1]

    for tag in tags:
        node = us_gaap.get(tag)
        if not isinstance(node, dict):
            continue
        units = node.get("units") or {}
        entries = units.get("shares") if isinstance(units, dict) else None
        if not isinstance(entries, list):
            continue
        exps: list[tuple[int, int]] = []
        uncovered: list[int] = []
        for idx, entry in enumerate(entries):
            if not isinstance(entry, dict):
                continue
            raw_val = entry.get("val")
            if raw_val is None:
                continue
            try:
                val = float(raw_val)
            except (TypeError, ValueError):
                continue
            if entry.get("accn") not in cover:
                uncovered.append(idx)
                continue
            exps.append((idx, _share_scale_exponent(val, cover[entry["accn"]])))
        refs = [
            (ref_end, float(entries[idx]["val"]))
            for idx, k in exps
            if k == 0 and (ref_end := _parse_iso_date(entries[idx].get("end"))) is not None
        ]
        if not refs:
            continue
        fixed = list(entries)
        changed = False
        # No cover count for the filing (BRK's FY2011 10-K tags only per-class
        # cover counts): scale against the nearest cover-verified fact itself.
        for idx in uncovered:
            uncovered_end = _parse_iso_date(entries[idx].get("end"))
            if uncovered_end is None:
                continue
            ref = _nearest_ref(refs, uncovered_end)
            k = _share_scale_exponent(float(entries[idx]["val"]), ref)
            if k:
                fixed[idx] = {
                    **entries[idx],
                    "val": float(entries[idx]["val"]) / (10 ** (3 * k)),
                }
                changed = True
        for idx, k in exps:
            if not k:
                continue
            scaled_end = _parse_iso_date(entries[idx].get("end"))
            if scaled_end is None:
                continue
            corrected = float(entries[idx]["val"]) / (10 ** (3 * k))
            ref = _nearest_ref(refs, scaled_end)
            lo, hi = _SHARE_SCALE_CONTINUITY_BAND
            if ref > 0 and lo <= corrected / ref <= hi:
                fixed[idx] = {**entries[idx], "val": corrected}
                changed = True
        if changed:
            out[tag] = {**node, "units": {**units, "shares": fixed}}
    return out


def _continuation_entry_matches_year(entry: dict[str, Any], year: int) -> bool:
    fy = entry.get("fy")
    if fy is not None:
        try:
            if int(fy) == year:
                return True
        except (TypeError, ValueError):
            pass
    end = _parse_iso_date(entry.get("end"))
    return end is not None and fiscal_year_label(end) == year


def split_adjusted_shares(
    us_gaap: dict[str, Any],
    *,
    basis_dates: dict[int, date] | None = None,
) -> dict[int, float]:
    """Annual diluted/basic/outstanding shares on a post-split basis.

    Per tag in TAG_PREFS["shares"] order (same per-year fill semantics as
    _series_for_tags: earlier tag wins a year it has):

    a) Period identity: for year Y, take the entry ``_pick_annual_by_year`` would
       pick for fy=Y and use its period key (start, end) — or (None, end) for
       instant tags like CommonStockSharesOutstanding. Duration facts must end
       within 31 days of E(Y); a prior-year comparative in this filing is not
       the current year. Instant facts stay max filed, then max end. Same unit
       list as today (_unit_entries prefer_shares).
    b) Latest restatement: for that exact period key, build the filed chain
       across ALL annual filings (any fy) and take the latest kept value, so
       restated post-split figures win. Walk filings in filed order (one
       median value per filed date). Drop a value whose ratio to the previous
       kept value is below 1/60, and compare the next filing to that kept
       value rather than to the dropped one. CPRT's FY2012 diluted shares
       were filed as 131428000 and then as 131428; the thousand-fold shrink
       is a source scale error and does not replace the kept value. A ratio
       above 60 is not kept as a jump. It starts a candidate larger scale
       (early filings in thousands, later filings in units). A second filing
       on that scale confirms it; a return to the abandoned scale drops the
       candidate as a glitch. Otherwise the latest kept value is on the
       larger scale.
    c) Basis-jump intervals, from every positive fact on this tag (annual,
       quarterly, YTD, any form). Per period key, build the same kept chain.
       For each consecutive kept pair (p, v_p) -> (n, v_n), r = v_n / v_p.
       The pair is same-basis when 1/1.15 <= r <= 1.15. It is an event
       otherwise (r is already inside 1/60..60). Each restatement pins a
       split to a filing window. A jump
       is {lo, hi, ratio}: the basis changed after filing lo and by filing hi.
       Process events sorted by (abs(log r), n-p) ascending so atomic and
       narrow events come first. For an event (p, n, r), I is the jumps whose
       (lo, hi] intersects (p, n], and C is the jumps in I fully inside
       (p <= lo and hi <= n). Enumerate subsets S of I with C ⊆ S (if |I| > 10,
       the only candidate is S = I) whose product of ratios is within the 1.15
       band of r. Exactly one match: the event is explained by those jumps, and
       each jump in S narrows to lo = max(lo, p), hi = min(hi, n) when lo < hi
       still holds. Several matches: explained, and the window is ambiguous so
       nothing narrows. No match: add a jump (p, n, r / product(C)) unless that
       residual is inside the 1.15 band. A composite restatement (CPRT's FY2023
       10-K moving two prior years by 4 after two separate 2:1 splits) is the
       product of the jumps it spans, so the 4x is not a third split. Then
       narrow with same-basis pairs, repeating until stable for at most 3
       passes: if p <= lo < n < hi, set lo = n (still pre-split at n); if
       lo < p < hi <= n, set hi = p (already post-split at p). For a year whose
       step (b) value was filed on date L, multiply by the product of jump.ratio
       over jumps with L < hi. A value filed on or after hi is already on the
       new basis, so a 10-K that already restated is not multiplied again when
       a later 10-Q restates quarterly comparatives. Split-ratio tags are
       ignored, and there are no per-ticker overrides: a reported ratio that
       never shows up in the share counts is not an adjustment.
    e) Values must stay positive floats; if a tag has no usable data fall
       through to the next tag as today.
    f) Years the ladder still lacks are filled from
       ``_continuation_share_series`` when that value is positive. Overlap
       years stay on the ladder (ARES 2024 stays CommonStockSharesOutstanding).
    """
    out: dict[int, float] = {}
    comparative_out: dict[int, float] = {}
    comparative_basis: dict[int, date] = {}
    for tag in TAG_PREFS["shares"]:
        node = us_gaap.get(tag)
        if not isinstance(node, dict):
            continue
        entries = _unit_entries(node, prefer_shares=True)
        tag_basis: dict[int, date] = {}
        tag_comp: dict[int, float] = {}
        tag_comp_basis: dict[int, date] = {}
        series = _split_adjusted_shares_for_tag(
            entries,
            basis_dates=tag_basis,
            comparative_out=tag_comp,
            comparative_basis_dates=tag_comp_basis,
        )
        for year, val in series.items():
            if year not in out and val > 0:
                out[year] = val
                if basis_dates is not None and year in tag_basis:
                    basis_dates[year] = tag_basis[year]
        for year, val in tag_comp.items():
            if year not in comparative_out and val > 0:
                comparative_out[year] = val
                if year in tag_comp_basis:
                    comparative_basis[year] = tag_comp_basis[year]
    for year, val in comparative_out.items():
        if year not in out and val > 0:
            out[year] = val
            if basis_dates is not None and year in comparative_basis:
                basis_dates[year] = comparative_basis[year]
    continuation = _continuation_share_series(us_gaap)
    if continuation is not None:
        cont_tag, cont_series = continuation
        cont_entries = (
            (us_gaap.get(cont_tag) or {}).get("units") or {}
        ).get("shares") or []
        for year, val in cont_series.items():
            if year not in out and val > 0:
                out[year] = val
                if basis_dates is not None and isinstance(cont_entries, list):
                    filed_dates = [
                        parsed
                        for entry in cont_entries
                        if isinstance(entry, dict)
                        and not entry.get("start")
                        and _is_annual(entry)
                        and _continuation_entry_matches_year(entry, year)
                        and (parsed := _parse_iso_date(entry.get("filed"))) is not None
                    ]
                    if filed_dates:
                        basis_dates[year] = max(filed_dates)
    return out


def _continuation_share_series(
    us_gaap: dict[str, Any],
) -> tuple[str, dict[int, float]] | None:
    """Instant share tag that continues ``CommonStockSharesOutstanding``.

    From the FY2025 10-K on, ARES stopped tagging non-dimensional
    ``CommonStockSharesOutstanding`` and moved the same total to
    ``InvestmentOwnedBalanceShares``. The two series agree within 1,000
    shares on every year-end from 2020–2024 (2024: 313,170,171 vs
    313,169,171). FY2025 is 327,034,461. Weighted-average basic and diluted
    counts are dimensional (per class) since 2016, so they are absent from
    companyfacts. This is a tag switch, not a latest-filed or duration miss.

    Base is ``_pick_annual_by_year`` on the shares unit of
    ``CommonStockSharesOutstanding``. Every other us-gaap tag that is not in
    ``TAG_PREFS["shares"]`` and that has a ``shares`` unit list is scanned.
    Only instant facts (no ``start``) are used, picked per fy with
    ``_pick_annual_by_year``. A tag qualifies when its last two fiscal years
    that overlap the base both agree within 0.5 percent
    (``|v/base-1| <= 0.005`` and ``base > 0``). It contributes only years
    after ``max(base)``. When several tags qualify, the alphabetically first
    name wins. Returns ``(tag, years)`` or None.
    """
    outstanding = us_gaap.get("CommonStockSharesOutstanding")
    if not isinstance(outstanding, dict):
        return None
    base = _pick_annual_by_year(_unit_entries(outstanding, prefer_shares=True))
    if not base:
        return None
    ladder_tags = set(TAG_PREFS["shares"])
    base_max = max(base)
    best: tuple[str, dict[int, float]] | None = None
    for tag, node in us_gaap.items():
        if tag in ladder_tags or not isinstance(node, dict):
            continue
        units = node.get("units") or {}
        if not isinstance(units, dict):
            continue
        entries = units.get("shares")
        if not isinstance(entries, list) or not entries:
            continue
        instants = [
            entry
            for entry in entries
            if isinstance(entry, dict) and not entry.get("start")
        ]
        if not instants:
            continue
        series = _pick_annual_by_year(instants)
        overlap = sorted(year for year in series if year in base)[-2:]
        if len(overlap) < 2:
            continue
        if any(
            base[year] <= 0 or abs(series[year] / base[year] - 1) > 0.005
            for year in overlap
        ):
            continue
        extension = {year: val for year, val in series.items() if year > base_max}
        if extension and (best is None or tag < best[0]):
            best = (tag, extension)
    return best


def _net_income_period_ends(us_gaap: dict[str, Any]) -> dict[int, date]:
    """E_ni(Y): anchor end of the first net-income tag with an annual duration for Y."""
    ends: dict[int, date] = {}
    for tag in TAG_PREFS["net_income"]:
        node = us_gaap.get(tag)
        if not isinstance(node, dict):
            continue
        entries = _unit_entries(node)
        for entry in entries:
            if not isinstance(entry, dict) or not entry.get("start"):
                continue
            if not _is_annual(entry):
                continue
            fy = entry.get("fy")
            if fy is None:
                continue
            try:
                year = int(fy)
            except (TypeError, ValueError):
                continue
            if year in ends:
                continue
            anchor, _anchor_days = _anchor_end_for_year(entries, year)
            if anchor is not None:
                ends[year] = anchor
    return ends


def _dividends_per_share_aligned(us_gaap: dict[str, Any]) -> dict[int, float]:
    """DPS per fy, kept only when a FY/10-K fact ends near that year's net income.

    Each ``TAG_PREFS["dividends_per_share"]`` tag in order contributes its
    annual value (``_pick_annual_by_year``), else its four-quarter sum.
    The first tag that fills a year wins. A year is kept only when that tag
    has at least one FY/10-K fact with ``fy == Y`` whose ``end`` is within
    31 days of ``E_ni(Y)`` (see ``_net_income_period_ends``). That drops
    prior-year DPS comparatives left in a filing whose current year paid
    nothing (CCL, BA, WYNN, HCA suspensions).

    Only duration facts count (issue #33). An instant DPS fact is a single
    declaration (JNJ FY2020 ``Declared`` 1.01 dated 2021-01-04; AMGN FY2016
    1.15), not the year's DPS. One-day "durations" (AIG's 0.32 per payment
    date) fail both the annual window and the quarter chain.

    A tag's year is skipped when a later DPS tag has the same year and the
    first value is below ``_DPS_OVERRIDE_RATIO`` of it (PLD FY2024
    ``Declared`` 0.01 vs ``CashPaid`` 3.84). That is not the common DPS.
    """
    ni_end = _net_income_period_ends(us_gaap)
    per_tag: list[dict[int, float]] = []
    for tag in TAG_PREFS["dividends_per_share"]:
        per_tag.append(_dps_series_for_tag(us_gaap, tag, ni_end))
    out: dict[int, float] = {}
    for idx, series in enumerate(per_tag):
        for year, value in series.items():
            if year in out:
                continue
            later = [s[year] for s in per_tag[idx + 1 :] if year in s]
            if later and value < _DPS_OVERRIDE_RATIO * max(later):
                continue
            out[year] = value
    return out


def _dps_series_for_tag(
    us_gaap: dict[str, Any], tag: str, ni_end: dict[int, date]
) -> dict[int, float]:
    """One DPS tag's NI-aligned annual series (see ``_dividends_per_share_aligned``)."""
    out: dict[int, float] = {}
    node = us_gaap.get(tag)
    if not isinstance(node, dict):
        return out
    entries = [
        entry
        for entry in _unit_entries(node)
        if isinstance(entry, dict) and entry.get("start")
    ]
    annual = _pick_annual_by_year(entries)
    quarters = _sum_contiguous_fy_quarters(entries)
    for year in set(annual) | set(quarters):
        if year not in ni_end:
            continue
        aligned = False
        for entry in entries:
            if not isinstance(entry, dict) or not _fy_or_10k(entry):
                continue
            fy = entry.get("fy")
            if fy is None:
                continue
            try:
                if int(fy) != year:
                    continue
            except (TypeError, ValueError):
                continue
            end = _parse_iso_date(entry.get("end"))
            if end is not None and abs((end - ni_end[year]).days) <= _END_ALIGN_DAYS:
                aligned = True
                break
        if not aligned:
            continue
        value = annual[year] if year in annual else quarters.get(year)
        if value is not None:
            out[year] = value
    return out


def _compose_dividends(
    us_gaap: dict[str, Any],
    adj_shares: dict[int, float],
) -> tuple[dict[int, float], dict[int, float]]:
    """Dividends ladder, with junk years left blank (issue #31).

    Replaces 734899f's DPS × shares numerator. Dual-class shares that
    receive no dividends make that product too high. DPS × shares is only
    the junk yardstick.

    ``adj_shares`` is the final ``split_adjusted_shares`` result, including
    the continuation fill. Aligned DPS is ``_dividends_per_share_aligned``.
    The ladder is ``TAG_PREFS["dividends"]`` (the per-tag rule from #28),
    except a $0 cash-flow value never wins a year where aligned declared
    DPS is positive. The walk falls through to the next step and tag; if
    none has a sane value the year stays absent (ALLE, LDOS, FCX). Raw
    counts are ``TAG_PREFS["shares"]`` with ``prefer_shares``, plus
    continuation years the raw series lacks.

    For each year with ``dps > 0``, raw and adjusted shares present,
    ``1/60 <= raw/adj <= 60`` (a wider gap is a source scale glitch), and a
    ladder value: ``implied = dps * raw``. The year is a candidate when
    ``abs(ladder) < 0.25 * implied`` — the cash-flow figure is under a
    quarter of what declared common DPS implies, so it is not the common
    dividend. ARES FY2024 is $64.6M against 3.72 × 313.17M shares; FY2025
    is $84.6M against 4.48 × 327.03M.

    The blanking runs only when the ticker has at least two candidate years
    (a structural mislabel, not a one-off special or a suspension year).
    Candidate years are deleted from the dividends series, so Dividends /
    Net Income, / Equity, and / Owner Earnings stay blank. Those years
    record ``dps * raw / adj`` on the per-share override (declared DPS on
    the current split-adjusted share basis; ARES 2025 is 4.48 because raw
    equals adjusted). Non-candidate years keep the ladder and return no
    per-share override. A year the ladder does not have stays empty.

    Upper bound (issue #33): a year whose ladder value exceeds
    ``MAX_DIVIDEND_TO_DPS_SHARES_RATIO * implied`` is blank on its own (no
    two-year minimum). That cash-flow line also carries preferred dividends
    or specials, so Dividends / Net Income and / Equity would overstate the
    common payout. The year gets the same per-share override as a junk
    year, so Dividends per Share stays on declared DPS. Two ratios are not
    "cash too high" and keep the ladder: ``QUARTERLY_RATE_RATIO_BAND``
    (the DPS tag is one quarter's rate) and above ``_SPLIT_ABS_HI`` (a unit
    scale error in shares or DPS, e.g. MCD FY2023 diluted shares in
    millions, XYL FY2015 DPS 0.0056).

    Returns ``(dividends, dividends_per_share_override)``.
    """
    dps = _dividends_per_share_aligned(us_gaap)
    ladder = _series_for_tags(
        us_gaap,
        TAG_PREFS["dividends"],
        reject=lambda y, v: v == 0 and dps.get(y, 0) > 0,
    )
    raw = _series_for_tags(us_gaap, TAG_PREFS["shares"], prefer_shares=True)
    continuation = _continuation_share_series(us_gaap)
    if continuation is not None:
        for year, val in continuation[1].items():
            if year not in raw:
                raw[year] = val
    candidates: dict[int, float] = {}
    over: dict[int, float] = {}
    for year, per_share in dps.items():
        if per_share is None or per_share <= 0:
            continue
        if year not in raw or year not in adj_shares or year not in ladder:
            continue
        adjusted = adj_shares[year]
        if adjusted == 0:
            continue
        scale = raw[year] / adjusted
        if not (_SPLIT_ABS_LO <= scale <= _SPLIT_ABS_HI):
            continue
        implied = per_share * raw[year]
        if abs(ladder[year]) < _DPS_OVERRIDE_RATIO * implied:
            candidates[year] = per_share * raw[year] / adjusted
        elif abs(ladder[year]) > MAX_DIVIDEND_TO_DPS_SHARES_RATIO * implied:
            ratio = abs(ladder[year]) / implied
            band_lo, band_hi = QUARTERLY_RATE_RATIO_BAND
            if ratio <= _SPLIT_ABS_HI and not (band_lo <= ratio <= band_hi):
                over[year] = per_share * raw[year] / adjusted
    if len(candidates) < _DPS_OVERRIDE_MIN_YEARS:
        candidates = {}
    overrides = {**candidates, **over}
    out = {year: val for year, val in ladder.items() if year not in overrides}
    return out, overrides


def _abs_series(series: dict[int, float]) -> dict[int, float]:
    return {y: abs(v) for y, v in series.items()}


def _compose_capex(us_gaap: dict[str, Any]) -> dict[int, float]:
    """Operating reinvestment cash outflow. Combined tag wins; no PPE+productive double count."""
    combined = _abs_series(_series_for_tags(us_gaap, TAG_PREFS["capex_combined"]))
    ppe = _abs_series(_series_for_tags(us_gaap, TAG_PREFS["capex_ppe"]))
    productive = _abs_series(_series_for_tags(us_gaap, TAG_PREFS["capex_productive"]))
    software = _abs_series(_series_for_tags(us_gaap, TAG_PREFS["capex_software"]))
    years = set(combined) | set(ppe) | set(productive) | set(software)
    out: dict[int, float] = {}
    for y in years:
        if y in combined:
            out[y] = combined[y]
            continue
        parts: list[float] = []
        if y in ppe:
            parts.append(ppe[y])
        elif y in productive:
            parts.append(productive[y])
        if y in software:
            parts.append(software[y])
        if parts:
            out[y] = sum(parts)
    return out


def _delta_nwc(
    year: int,
    ar: dict[int, float],
    inventory: dict[int, float],
    ap: dict[int, float],
) -> float | None:
    prev = year - 1
    terms: list[float] = []
    if year in ar and prev in ar:
        terms.append(ar[year] - ar[prev])
    if year in inventory and prev in inventory:
        terms.append(inventory[year] - inventory[prev])
    if year in ap and prev in ap:
        terms.append(-(ap[year] - ap[prev]))
    if not terms:
        return None
    return sum(terms)


def _resolve_ocf(
    us_gaap: dict[str, Any],
    net_income: dict[int, float],
    da: dict[int, float],
) -> dict[int, float]:
    """Reported OCF, then cash-identity, then NI+D&A−ΔNWC when WC pairs exist."""
    ocf = dict(_series_for_tags(us_gaap, TAG_PREFS["operating_cf"]))
    d_cash = _series_for_tags(us_gaap, TAG_PREFS["change_in_cash"])
    cfi = _series_for_tags(us_gaap, TAG_PREFS["investing_cf"])
    cff = _series_for_tags(us_gaap, TAG_PREFS["financing_cf"])
    fx = _series_for_tags(us_gaap, TAG_PREFS["fx_effect"])
    ar = _series_for_tags(us_gaap, TAG_PREFS["accounts_receivable"])
    inventory = _series_for_tags(us_gaap, TAG_PREFS["inventory"])
    ap = _series_for_tags(us_gaap, TAG_PREFS["accounts_payable"])

    years = (
        set(ocf)
        | set(d_cash)
        | set(cfi)
        | set(cff)
        | set(net_income)
        | set(da)
        | set(ar)
        | set(inventory)
        | set(ap)
    )
    for y in years:
        if y in ocf:
            continue
        if y in d_cash and y in cfi and y in cff:
            ocf[y] = d_cash[y] - cfi[y] - cff[y] - fx.get(y, 0.0)
            continue
        if y in net_income and y in da:
            dnwc = _delta_nwc(y, ar, inventory, ap)
            if dnwc is not None:
                ocf[y] = net_income[y] + da[y] - dnwc
    return ocf


def _owner_earnings(
    ocf: dict[int, float], capex: dict[int, float], da: dict[int, float]
) -> dict[int, float]:
    out: dict[int, float] = {}
    for y, ocf_y in ocf.items():
        has_capex = y in capex
        has_da = y in da
        if not has_capex and not has_da:
            continue
        if has_capex and has_da:
            maint = min(capex[y], da[y])
        elif has_capex:
            maint = capex[y]
        else:
            maint = da[y]
        out[y] = ocf_y - maint
    return out


# Explicit 0 on one of these is evidence of no debt. A 0 on a component tag
# is not, by itself: an all-zero partial ladder is treated like no ladder.
_DEBT_TOTAL_TAGS = (
    "LongTermDebt",
    "DebtLongtermAndShorttermCombinedAmount",
    "LongTermDebtAndCapitalLeaseObligations",
    "DebtInstrumentCarryingAmount",
)
_SUPPLEMENTAL_LONG_TAGS = (
    "ConvertibleLongTermNotesPayable",
    "ConvertibleDebtNoncurrent",
    "NotesPayable",
    "SeniorNotes",
    "UnsecuredDebt",
    "UnsecuredLongTermDebt",
    "SecuredDebt",
    "OtherLongTermDebtNoncurrent",
)
_SUPPLEMENTAL_SHORT_TAGS = (
    "OtherShortTermBorrowings",
    "LineOfCredit",
)
# 0.15% of revenue. Interest at or below this stays a zero debt_state;
# strictly above downgrades that year to unknown. See compose_debt.
MATERIAL_INTEREST_PCT_OF_REVENUE = 0.0015
_MATURITY_PREFIX = "LongTermDebtMaturitiesRepaymentsOfPrincipal"


def compose_debt(
    us_gaap: dict[str, Any],
) -> tuple[dict[int, float], dict[int, str]]:
    """Per fiscal year debt total and debt_state from the US-GAAP ladder.

    One annual series per tag (``_series_for_tags`` / ``_pick_annual_by_year``).
    Tags are ``TAG_PREFS["debt_ladder"]``. Same fiscal year only; values are
    never taken from a different year.

    The ladder tags overlap (``SeniorNotes`` ⊂ ``UnsecuredDebt`` ⊂ ``NotesPayable``,
    and likewise for the convertible, secured, and combined-amount concepts).
    Never sum overlapping tags. Only values present that year are used.

    * ``standard`` is the v1 combination, unchanged, and is absent when none of
      its tags are present. Long-term block: if ``LongTermDebt`` is present,
      use it alone (it already includes current maturities). Otherwise
      noncurrent is the first present of ``LongTermDebtNoncurrent`` and
      ``LongTermDebtAndCapitalLeaseObligations``, and current maturities are
      the first present of ``LongTermDebtCurrent`` and
      ``LongTermDebtAndCapitalLeaseObligationsCurrent``. Short-term block:
      ``DebtCurrent`` already includes current maturities and short borrowings,
      so it replaces both — except when ``LongTermDebt`` was used, because
      ``DebtCurrent`` overlaps those current maturities. Then add
      ``ShortTermBorrowings`` if present, else ``CommercialPaper`` (the former
      already includes commercial paper; never add both). So when
      ``LongTermDebt`` is present, standard = LongTermDebt + (ShortTermBorrowings
      or CommercialPaper). Otherwise standard = noncurrent + (DebtCurrent if
      present, else current maturities + (ShortTermBorrowings or CommercialPaper),
      skipping ``ShortTermBorrowings`` when it equals ``LongTermDebtCurrent``).
    * ``supplemental`` is the max of the values present among
      ``ConvertibleLongTermNotesPayable``, ``ConvertibleDebtNoncurrent``,
      ``NotesPayable``, ``SeniorNotes``, ``UnsecuredDebt``,
      ``UnsecuredLongTermDebt``, ``SecuredDebt``, ``OtherLongTermDebtNoncurrent``,
      and ``SecuredDebt + UnsecuredDebt`` when both are present, plus the max
      of the values present among ``OtherShortTermBorrowings`` and
      ``LineOfCredit``. Each of those two max terms is included only when at
      least one of its inputs is present. ``supplemental`` is absent when
      neither term is present.
    * ``total`` is the max of the candidates present among
      ``DebtLongtermAndShorttermCombinedAmount``, ``DebtInstrumentCarryingAmount``,
      ``standard``, and ``supplemental``. Taking the max of alternative
      estimates avoids double counting. The result can be a lower bound when
      the filed components are fragmentary (a notes tag may omit other
      borrowings that were not tagged).
    * If no tag from the full ladder is present that year, ``total`` is None
      and that year is omitted from the totals map (debt is None at the
      statement layer).

    ``debt_state`` is ``"positive"`` when total > 0. It is ``"zero"`` only with
    evidence: (a) total == 0 and at least one total tag is explicitly 0 that
    year (``LongTermDebt``, ``DebtLongtermAndShorttermCombinedAmount``,
    ``LongTermDebtAndCapitalLeaseObligations``, ``DebtInstrumentCarryingAmount``);
    or (b) no ladder tag is present that year but us-gaap ``Liabilities`` has
    an annual value that year; or (c) ladder tags are present but every present
    ladder value is 0 and none of those present-zero tags is a total tag. A
    partial zero counts no more and no less than the tag being absent, so (c)
    uses the same state as the no-ladder path: ``"zero"`` when ``Liabilities``
    is reported that FY, otherwise ``"unknown"``. ``total`` stays 0.0 (debt is
    0 on the statement). Otherwise ``"unknown"``. Years with no ladder tag and
    no ``Liabilities`` value are omitted from the state map (callers treat a
    missing year as unknown). A year on path (c) stays in the state map even
    when ``Liabilities`` is absent.

    Two cross-checks downgrade a would-be ``"zero"`` to ``"unknown"``. They
    never change ``"positive"`` or an already ``"unknown"`` year, and they
    never add to the debt total.

    Interest materiality. Per FY, interest is the max of the absolute annual
    values present among ``InterestExpense``, ``InterestExpenseDebt``,
    ``InterestExpenseNonoperating``, and ``InterestPaidNet``
    (``TAG_PREFS["debt_interest"]``). Also include
    ``abs(InterestIncomeExpenseNet)`` when that tag
    (``TAG_PREFS["debt_interest_net"]``) is negative — net interest expense.
    A positive ``InterestIncomeExpenseNet`` is net interest income and is
    ignored. Revenue is the same tag ladder the statements use
    (``_series_for_tags(us_gaap, TAG_PREFS["revenue"])``) for that FY. When
    revenue is present and > 0, interest strictly greater than
    ``MATERIAL_INTEREST_PCT_OF_REVENUE * revenue`` (0.0015, 0.15%) downgrades
    ``"zero"`` to ``"unknown"``; interest at or below the threshold stays
    ``"zero"``. When revenue is missing or <= 0, be conservative: any
    interest > 0 downgrades to ``"unknown"``.

    Hard maturity evidence, with no threshold. If any us-gaap tag whose name
    starts with ``LongTermDebtMaturitiesRepaymentsOfPrincipal``
    (``NextTwelveMonths``, ``InYearTwo`` through ``InYearFive``,
    ``AfterYearFive``, ``RemainderOfFiscalYear``, and the rest of that
    prefix) has an annual value > 0 in that FY, a would-be ``"zero"`` becomes
    ``"unknown"``. Those amounts are not added to the debt total.
    """
    ladder = TAG_PREFS["debt_ladder"]
    series = {tag: _series_for_tags(us_gaap, [tag]) for tag in ladder}
    liabilities = _series_for_tags(us_gaap, ["Liabilities"])
    interest = {
        tag: _series_for_tags(us_gaap, [tag]) for tag in TAG_PREFS["debt_interest"]
    }
    interest_net = _series_for_tags(us_gaap, TAG_PREFS["debt_interest_net"])
    revenue = _series_for_tags(us_gaap, TAG_PREFS["revenue"])
    maturity = {
        name: _pick_annual_by_year(_unit_entries(node))
        for name, node in us_gaap.items()
        if isinstance(name, str)
        and name.startswith(_MATURITY_PREFIX)
        and isinstance(node, dict)
    }

    def _has(tag: str, year: int) -> bool:
        return year in series.get(tag, {})

    def _first(year: int, tags: tuple[str, ...] | list[str]) -> float | None:
        for tag in tags:
            if _has(tag, year):
                return series[tag][year]
        return None

    def _standard(year: int) -> float | None:
        parts: list[float] = []
        if _has("LongTermDebt", year):
            parts.append(series["LongTermDebt"][year])
            short = _first(year, ("ShortTermBorrowings", "CommercialPaper"))
            if short is not None:
                parts.append(short)
        else:
            noncurrent = _first(
                year,
                (
                    "LongTermDebtNoncurrent",
                    "LongTermDebtAndCapitalLeaseObligations",
                ),
            )
            if noncurrent is not None:
                parts.append(noncurrent)
            if _has("DebtCurrent", year):
                parts.append(series["DebtCurrent"][year])
            else:
                current_mat = _first(
                    year,
                    (
                        "LongTermDebtCurrent",
                        "LongTermDebtAndCapitalLeaseObligationsCurrent",
                    ),
                )
                if current_mat is not None:
                    parts.append(current_mat)
                short = _first(year, ("ShortTermBorrowings", "CommercialPaper"))
                same_as_current = (
                    _has("LongTermDebtCurrent", year)
                    and _has("ShortTermBorrowings", year)
                    and series["LongTermDebtCurrent"][year]
                    == series["ShortTermBorrowings"][year]
                )
                if short is not None and not same_as_current:
                    parts.append(short)
        if not parts:
            return None
        return sum(parts)

    def _supplemental(year: int) -> float | None:
        long_vals = [
            series[tag][year] for tag in _SUPPLEMENTAL_LONG_TAGS if _has(tag, year)
        ]
        if _has("SecuredDebt", year) and _has("UnsecuredDebt", year):
            long_vals.append(
                series["SecuredDebt"][year] + series["UnsecuredDebt"][year]
            )
        short_vals = [
            series[tag][year] for tag in _SUPPLEMENTAL_SHORT_TAGS if _has(tag, year)
        ]
        parts: list[float] = []
        if long_vals:
            parts.append(max(long_vals))
        if short_vals:
            parts.append(max(short_vals))
        if not parts:
            return None
        return sum(parts)

    def _interest_amount(year: int) -> float:
        present: list[float] = []
        for by_year in interest.values():
            if year in by_year:
                present.append(abs(by_year[year]))
        net = interest_net.get(year)
        if net is not None and net < 0:
            present.append(abs(net))
        if not present:
            return 0.0
        return max(present)

    def _interest_material(year: int) -> bool:
        amount = _interest_amount(year)
        if amount <= 0:
            return False
        rev = revenue.get(year)
        if rev is None or rev <= 0:
            return True
        return amount > MATERIAL_INTEREST_PCT_OF_REVENUE * rev

    def _maturity_positive(year: int) -> bool:
        return any(by_year.get(year, 0.0) > 0 for by_year in maturity.values())

    years = set(liabilities)
    for by_year in series.values():
        years |= set(by_year)

    totals: dict[int, float] = {}
    states: dict[int, str] = {}
    for year in years:
        ladder_present = any(_has(tag, year) for tag in ladder)
        if not ladder_present:
            state = "zero" if year in liabilities else "unknown"
        else:
            candidates: list[float] = []
            for tag in (
                "DebtLongtermAndShorttermCombinedAmount",
                "DebtInstrumentCarryingAmount",
            ):
                if _has(tag, year):
                    candidates.append(series[tag][year])
            standard = _standard(year)
            if standard is not None:
                candidates.append(standard)
            supplemental = _supplemental(year)
            if supplemental is not None:
                candidates.append(supplemental)
            if not candidates:
                state = "unknown"
            else:
                total = max(candidates)
                totals[year] = total
                present_tags = [tag for tag in ladder if _has(tag, year)]
                present_zero = [tag for tag in present_tags if series[tag][year] == 0]
                all_present_zero = len(present_zero) == len(present_tags)
                zero_on_total = any(tag in _DEBT_TOTAL_TAGS for tag in present_zero)
                if total > 0:
                    state = "positive"
                elif all_present_zero and not zero_on_total:
                    # Partial zeros are the same as a missing ladder.
                    state = "zero" if year in liabilities else "unknown"
                elif total == 0 and zero_on_total:
                    state = "zero"
                else:
                    state = "unknown"
        if state == "zero" and (_interest_material(year) or _maturity_positive(year)):
            state = "unknown"
        states[year] = state
    return totals, states


def _supported_annual_end(counts: dict[date, int]) -> date:
    """Latest annual end that the statements actually support.

    A later end with fewer than one fifth of the facts of the busiest end
    is a stray concept (segment count, purchase-accounting adjustment), not
    the filing's period end.
    """
    busiest = max(counts.values())
    supported = [end for end, count in counts.items() if count * 5 >= busiest]
    return max(supported or counts)


def fiscal_year_label(end: date) -> int:
    """Fiscal-year label for an annual period, derived from its end date.

    The label is the calendar year of the period end. One exception covers
    52/53-week filers whose "December" year runs a few days into January:
    a year ending in the first 7 days of January (for example 2026-01-03)
    belongs to the prior year (FY2025). Years that end early in any other
    month keep the end date's year: STX's 53-week year ended 2026-07-03 is
    FY2026, and AAPL's ended 2025-09-27 is FY2025.
    """
    if end.month == 1 and end.day <= 7:
        return end.year - 1
    return end.year


def normalize_fiscal_years(companyfacts: dict[str, Any]) -> dict[str, Any]:
    """Label each 10-K's facts by that filing's period end, not the filer's ``fy``.

    companyfacts ``fy`` is the filing's DocumentFiscalYearFocus, and every
    comparative fact in a 10-K inherits it. Filers get it wrong (STX's 10-K
    for the year ended 2025-06-27 says fy=2027, FRT's for 2025-12-31 says
    fy=2024, CRWD's FY2023-25 10-Ks are one year low) and some rename years
    midstream (TJX in 2022). So each 10-K accession is re-keyed to
    ``fiscal_year_label(own period end)``. That end is the latest ~annual
    (300-380 day) duration the statements support. A sparse later end does
    not outvote them (SKYD's three segment-count facts versus the
    predecessor year). Comparatives keep the filing's group and the anchor
    separates them. Facts dated after the filing date are ignored. A filer
    that names a late-January year after the prior calendar year therefore
    shows the end-date year instead (e.g. a year ended 2026-01-31 is FY2026).
    """
    facts = companyfacts.get("facts") or {}
    us_gaap = facts.get("us-gaap") or {}
    if not isinstance(us_gaap, dict):
        return companyfacts
    accn_end: dict[str, date] = {}
    accn_fy: dict[str, int] = {}
    accn_form: dict[str, str] = {}
    fy_meta = companyfacts.get(_FY_META_KEY)
    if isinstance(fy_meta, dict):
        accn_end = {
            a: parsed
            for a, raw in (fy_meta.get("accn_end") or {}).items()
            if (parsed := _parse_iso_date(raw)) is not None
        }
        accn_fy = {a: int(v) for a, v in (fy_meta.get("accn_fy") or {}).items()}
        accn_form = dict(fy_meta.get("accn_form") or {})
    else:
        # Annual ends per accession, so a handful of stray full-span facts
        # (segment counts, purchase-accounting adjustments) cannot outvote the
        # financial statements. SKYD's first 10-K has three such facts ending
        # 2025-12-31 against ~120 statement facts ending 2024-12-31.
        end_counts: dict[str, dict[date, int]] = defaultdict(lambda: defaultdict(int))
        for node in us_gaap.values():
            units = (node or {}).get("units") if isinstance(node, dict) else None
            for entries in (units or {}).values():
                for e in entries if isinstance(entries, list) else []:
                    if not isinstance(e, dict) or e.get("fp") != "FY":
                        continue
                    if not str(e.get("form") or "").startswith("10-K"):
                        continue
                    accn = e.get("accn")
                    if accn:
                        accn_form.setdefault(accn, str(e.get("form")).upper())
                    start = _parse_iso_date(e.get("start"))
                    end = _parse_iso_date(e.get("end"))
                    raw_fy = e.get("fy")
                    if raw_fy is None:
                        continue
                    try:
                        fy = int(raw_fy)
                    except (TypeError, ValueError):
                        continue
                    filed = _parse_iso_date(e.get("filed"))
                    if not accn or start is None or end is None:
                        continue
                    if not 300 <= (end - start).days <= 380:
                        continue
                    # A period can't end after its filing date (TEL's FY2024
                    # 10-K carries a stray annual fact ending 2025-03-28).
                    if filed is not None and end > filed:
                        continue
                    accn_fy.setdefault(accn, fy)
                    end_counts[accn][end] += 1
        for accn, counts in end_counts.items():
            accn_end[accn] = _supported_annual_end(counts)
    fixes = {
        a: fiscal_year_label(end)
        for a, end in accn_end.items()
        if fiscal_year_label(end) != accn_fy[a]
    }
    # Transition periods (#49): a 10-KT after a fiscal year-end change also
    # reports the short stub between the old and new year-ends (FERG:
    # 2025-08-01 -> 2025-12-31, five months). The stub is not a fiscal year,
    # so its facts (durations and stub-end instants, i.e. anything ending
    # after the filing's own latest ~annual period) are dropped from annual
    # selection. The 10-KT's full-year comparatives stay and are labelled
    # by their own end like any 10-K.
    stubs = {
        a: end
        for a, end in accn_end.items()
        if a in accn_form and accn_form[a].startswith("10-KT")
    }
    for a, form in accn_form.items():
        if form.startswith("10-KT") and a not in stubs:
            stubs[a] = date.min  # no full-year fact at all: whole filing is a stub
    if not fixes and not stubs:
        return companyfacts

    def _is_stub(e: dict[str, Any]) -> bool:
        accn = e.get("accn")
        if accn is None:
            return False
        cutoff = stubs.get(accn)
        if cutoff is None:
            return False
        end = _parse_iso_date(e.get("end"))
        return end is not None and end > cutoff

    new_gaap: dict[str, Any] = {}
    for tag, node in us_gaap.items():
        if not isinstance(node, dict):
            new_gaap[tag] = node
            continue
        new_units = {}
        for unit, entries in (node.get("units") or {}).items():
            if not isinstance(entries, list):
                new_units[unit] = entries
                continue
            new_units[unit] = [
                {**e, "fy": fixes[e["accn"]]}
                if isinstance(e, dict)
                and e.get("fp") == "FY"
                and e.get("accn") in fixes
                else e
                for e in entries
                if not (isinstance(e, dict) and _is_stub(e))
            ]
        new_gaap[tag] = {**node, "units": new_units}
    return {**companyfacts, "facts": {**facts, "us-gaap": new_gaap}}


def _compose_total_liabilities(
    us_gaap: dict[str, Any],
    debt: dict[int, float],
) -> dict[int, float]:
    """Total liabilities per FY.

    Prefer the annual ``Liabilities`` tag. When that tag is missing for a
    year, use ``LiabilitiesAndStockholdersEquity`` minus total equity.
    Equity is ``StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest``
    when that tag has an annual value, otherwise ``StockholdersEquity``.
    ``LiabilitiesCurrent`` is never a total. A year with neither path is
    omitted (the statement shows a dash). A total below debt for that year
    is also omitted, with a warning.
    """
    reported = _series_for_tags(us_gaap, TAG_PREFS["total_liabilities"])
    lae = _series_for_tags(us_gaap, TAG_PREFS["liabilities_and_equity"])
    equity = _series_for_tags(us_gaap, TAG_PREFS["equity_for_liabilities"])
    out: dict[int, float] = {}
    for year in set(reported) | set(lae):
        if year in reported:
            value = reported[year]
        elif year in equity:
            value = lae[year] - equity[year]
        else:
            continue
        owed = debt.get(year)
        if owed is not None and value < owed:
            logger.warning(
                "total liabilities %s below debt %s for fy %s; omitting",
                value,
                owed,
                year,
            )
            continue
        out[year] = value
    return out


def map_companyfacts_to_statements(
    companyfacts: dict[str, Any],
    *,
    financial: bool = False,
) -> tuple[list[int], dict[int, StatementRow]]:
    """Map companyfacts JSON → (years newest-first, statements[year][field])."""
    facts = companyfacts.get("facts") or {}
    us_gaap = facts.get("us-gaap") or {}
    if not isinstance(us_gaap, dict) or not us_gaap:
        raise ValueError("companyfacts missing us-gaap facts")
    companyfacts = normalize_fiscal_years(companyfacts)
    us_gaap = rescale_share_facts(companyfacts)

    revenue = _series_for_tags(us_gaap, TAG_PREFS["revenue"], short_context_annual=True)
    net_income = _series_for_tags(us_gaap, TAG_PREFS["net_income"])
    equity = _series_for_tags(us_gaap, TAG_PREFS["equity"])
    stockholders_equity = _series_for_tags(us_gaap, ["StockholdersEquity"])
    goodwill = _series_for_tags(us_gaap, ["Goodwill"], later_comparative=True)
    intangibles_ex_goodwill = _series_for_tags(
        us_gaap, ["IntangibleAssetsNetExcludingGoodwill"], later_comparative=True
    )
    preferred_stock = _series_for_tags(
        us_gaap, ["PreferredStockValue"], later_comparative=True
    )
    assets = _series_for_tags(us_gaap, TAG_PREFS["assets"])
    cash_source: dict[int, str] = {}
    cash = _series_for_tags(us_gaap, TAG_PREFS["cash"], source=cash_source)
    share_basis_dates: dict[int, date] = {}
    shares = split_adjusted_shares(us_gaap, basis_dates=share_basis_dates)
    dividends, dividends_per_share = _compose_dividends(us_gaap, shares)

    debt, debt_states = compose_debt(us_gaap)
    liabilities = _compose_total_liabilities(us_gaap, debt)

    da = _abs_series(_series_for_tags(us_gaap, TAG_PREFS["da"]))
    ocf = _resolve_ocf(us_gaap, net_income, da)
    capex = _compose_capex(us_gaap)
    # Banks, insurers, and brokers: operating cash flow tracks deposits and
    # trading books, and capex / D&A tags are a poor maintenance proxy.
    # Owner earnings is net income in each year that reports it (#84).
    if financial:
        owner_earnings = dict(net_income)
    else:
        owner_earnings = _owner_earnings(ocf, capex, da)

    all_years = sorted(
        set(revenue)
        | set(net_income)
        | set(equity)
        | set(assets)
        | set(liabilities)
        | set(debt)
        | set(owner_earnings)
        | set(dividends)
        | set(shares)
        | set(cash),
        reverse=True,
    )
    # Prefer years that have revenue or net_income (core 10-K presence)
    core = [y for y in all_years if y in revenue or y in net_income]
    years = core or all_years

    statements: dict[int, StatementRow] = {}
    for y in years:
        row: StatementRow = {
            "revenue": revenue.get(y),
            "net_income": net_income.get(y),
            "equity": equity.get(y),
            "assets": assets.get(y),
            "total_liabilities": liabilities.get(y),
            "debt": debt.get(y),
            "owner_earnings": owner_earnings.get(y),
            "dividends": dividends.get(y),
            "shares": shares.get(y),
            "cash": cash.get(y),
        }
        # Extra keys are not FIELDS members; the sources gap note is unchanged.
        row["debt_state"] = debt_states.get(y, "unknown")
        row["dividends_per_share"] = dividends_per_share.get(y)
        row["cash_tag"] = cash_source.get(y)
        row["shares_basis_date"] = share_basis_dates.get(y)
        row["stockholders_equity"] = stockholders_equity.get(y)
        row["goodwill"] = goodwill.get(y)
        row["intangibles_ex_goodwill"] = intangibles_ex_goodwill.get(y)
        row["preferred_stock"] = preferred_stock.get(y)
        statements[y] = row
    return years, statements


def entity_name(companyfacts: dict[str, Any]) -> str | None:
    raw = companyfacts.get("entityName")
    if not isinstance(raw, str):
        return None
    name = raw.strip()
    return name or None


_PREDECESSORS_PATH = (
    Path(__file__).resolve().parent.parent / "data" / "cik_predecessors.json"
)


def predecessor_ciks(cik: str | int, path: Path | None = None) -> list[str]:
    """Predecessor CIKs for a successor issuer (8-K12B reorganizations)."""
    try:
        raw = json.loads((path or _PREDECESSORS_PATH).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    entry = (
        (raw.get("map") or {}).get(_normalize_cik(cik))
        if isinstance(raw, dict)
        else None
    )
    if not isinstance(entry, dict):
        return []
    return [
        _normalize_cik(p) for p in entry.get("predecessors") or [] if str(p).strip()
    ]


def _period_id(entry: dict[str, Any]) -> tuple[Any, ...]:
    return (
        entry.get("start"),
        entry.get("end"),
        entry.get("fy"),
        entry.get("fp"),
        entry.get("form"),
    )


def merge_predecessor_facts(
    successor: dict[str, Any], predecessor: dict[str, Any]
) -> dict[str, Any]:
    """Merge predecessor us-gaap/dei facts under the successor.

    For each tag/unit, predecessor entries are added only for periods
    (start, end) the successor does not already report, so successor
    values win wherever both exist. Entity name and CIK stay the successor's.
    """
    out = {
        **successor,
        "facts": {
            ns: {
                t: {
                    **node,
                    "units": {u: list(v) for u, v in (node.get("units") or {}).items()},
                }
                for t, node in tags.items()
            }
            for ns, tags in (successor.get("facts") or {}).items()
        },
    }
    for ns in ("us-gaap", "dei"):
        pred_tags = (predecessor.get("facts") or {}).get(ns) or {}
        dest = out["facts"].setdefault(ns, {})
        for tag, node in pred_tags.items():
            dnode = dest.setdefault(
                tag, {k: v for k, v in node.items() if k != "units"} | {"units": {}}
            )
            for unit, entries in (node.get("units") or {}).items():
                existing = dnode["units"].setdefault(unit, [])
                # Keep each predecessor filing whole (#49). Deduping on the
                # period alone dropped a predecessor 10-K's own current year
                # whenever the successor repeated it as a comparative, so the
                # predecessor's prior-year comparative became that year's
                # value (FERG FY2022/2023 showed FY2021). A filing the
                # successor also carries (same accession) is still skipped.
                have = {(e.get("accn"), e.get("start"), e.get("end")) for e in existing}
                succ_periods = {(e.get("start"), e.get("end")) for e in existing}
                existing.extend(
                    e
                    for e in entries
                    if (e.get("accn"), e.get("start"), e.get("end")) not in have
                    and (
                        e.get("accn")
                        or (e.get("start"), e.get("end")) not in succ_periods
                    )
                )
    succ_meta = successor.get(_FY_META_KEY)
    pred_meta = predecessor.get(_FY_META_KEY)
    if isinstance(succ_meta, dict) and isinstance(pred_meta, dict):
        merged_meta: dict[str, Any] = {}
        for field in ("accn_end", "accn_fy", "accn_form"):
            combined = dict(pred_meta.get(field) or {})
            combined.update(succ_meta.get(field) or {})
            merged_meta[field] = combined
        out[_FY_META_KEY] = merged_meta
    else:
        out.pop(_FY_META_KEY, None)
    if _LATEST_FILED_KEY in successor or _LATEST_FILED_KEY in predecessor:
        succ_latest = latest_filed(successor)
        pred_latest = latest_filed(predecessor)
        candidates = [d for d in (succ_latest, pred_latest) if d is not None]
        out[_LATEST_FILED_KEY] = max(candidates).isoformat() if candidates else None
    return out


def latest_filed(companyfacts: dict[str, Any]) -> date | None:
    """Latest ISO ``filed`` date across every us-gaap fact in companyfacts."""
    if isinstance(companyfacts, dict) and _LATEST_FILED_KEY in companyfacts:
        raw = companyfacts[_LATEST_FILED_KEY]
        return _parse_iso_date(raw) if isinstance(raw, str) else None
    facts = companyfacts.get("facts") if isinstance(companyfacts, dict) else None
    us_gaap = facts.get("us-gaap") if isinstance(facts, dict) else None
    if not isinstance(us_gaap, dict):
        return None
    latest: date | None = None
    for node in us_gaap.values():
        if not isinstance(node, dict):
            continue
        units = node.get("units")
        if not isinstance(units, dict):
            continue
        for entries in units.values():
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                filed = _parse_iso_date(entry.get("filed"))
                if filed is not None and (latest is None or filed > latest):
                    latest = filed
    return latest


def apply_market_splits(
    statements: dict[int, StatementRow],
    splits: list[Any],
    *,
    basis: date | None = None,
) -> None:
    """Adjust statement shares and reported DPS for splits dated after row basis."""
    if not splits:
        return
    for row in statements.values():
        row_basis = row.get("shares_basis_date") or basis
        if not isinstance(row_basis, date):
            continue
        factor = 1.0
        for split in splits:
            if (
                split.ex_date > row_basis
                and split.ratio > 0
                and math.isfinite(split.ratio)
            ):
                factor *= split.ratio
        if factor == 1.0 or not math.isfinite(factor) or factor <= 0:
            continue
        if (row_shares := row.get("shares")) is not None:
            row["shares"] = row_shares * factor
        if (row_dps := row.get("dividends_per_share")) is not None:
            row["dividends_per_share"] = row_dps / factor


def _copy_statements_result(
    result: tuple[list[int], dict[int, StatementRow], str, str | None],
) -> tuple[list[int], dict[int, StatementRow], str, str | None]:
    years, statements, cik, name = result
    copied: dict[int, StatementRow] = {y: row.copy() for y, row in statements.items()}
    return list(years), copied, cik, name


def _get_statements_cache(
    ticker_key: str,
    now: float,
) -> tuple[list[int], dict[int, StatementRow], str, str | None] | None:
    with _lock:
        entry = _statements_cache.get(ticker_key)
        if entry is None:
            return None
        stored_at, result = entry
        if now - stored_at >= _CACHE_TTL_S:
            _statements_cache.pop(ticker_key, None)
            return None
        _statements_cache.move_to_end(ticker_key)
        return _copy_statements_result(result)


def _put_statements_cache(
    ticker_key: str,
    result: tuple[list[int], dict[int, StatementRow], str, str | None],
    now: float,
) -> None:
    stored = _copy_statements_result(result)
    with _lock:
        _statements_cache.pop(ticker_key, None)
        _statements_cache[ticker_key] = (now, stored)
        while len(_statements_cache) > _STATEMENTS_CACHE_MAX_ENTRIES:
            _statements_cache.popitem(last=False)


def statements_for_ticker(
    ticker: str,
    *,
    meta: dict[str, Any] | None = None,
) -> tuple[list[int], dict[int, StatementRow], str, str | None]:
    """Resolve ticker → companyfacts → statements.

    Returns (years, statements, cik, company_name).
    Optional ``meta`` is forwarded to ``fetch_companyfacts`` for cache_source.
    """
    ticker_key = ticker.upper().strip()
    now = time.time()
    cached = _get_statements_cache(ticker_key, now)
    if cached is not None:
        if meta is not None:
            meta["cache_source"] = "mem"
        return cached
    cik = resolve_cik(ticker)
    try:
        payload = fetch_companyfacts(cik, meta=meta)
    except ValueError as exc:
        if "no companyfacts" in str(exc).lower():
            raise ValueError(f"ticker found, no annual 10-K facts for {ticker}") from exc
        raise
    for pred in predecessor_ciks(cik):
        try:
            payload = merge_predecessor_facts(payload, fetch_companyfacts(pred))
        except Exception:  # noqa: BLE001, S112 - predecessor is best-effort history
            continue
    from app.classification import is_financial_company

    try:
        years, statements = map_companyfacts_to_statements(
            payload, financial=is_financial_company(ticker)
        )
    except ValueError as exc:
        if "missing us-gaap facts" in str(exc).lower():
            raise ValueError(f"ticker found, no annual 10-K facts for {ticker}") from exc
        raise
    # Multi-class issuers (#53): traded-class equivalent shares from each
    # 10-K's per-class XBRL facts, only where companyfacts has none.
    from app import share_classes

    share_classes.apply(cik, statements)
    if not years:
        raise ValueError(f"ticker found, no annual 10-K facts for {ticker}")
    from app import quote

    apply_market_splits(
        statements, quote.recent_splits(ticker), basis=latest_filed(payload)
    )
    result = (years, statements, cik, entity_name(payload))
    _put_statements_cache(ticker_key, result, time.time())
    return result
