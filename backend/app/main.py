import json
import logging
import os
import sys
import time
import uuid
from typing import Any, Literal

import dotenv
import fastapi
import fastapi.concurrency
import fastapi.middleware.cors
import pydantic

from app.edgar import CompanyfactsBusy
from app.metrics import (
    LOCKED_LABELS,
    SCHEMA_VERSION,
    TREASURY_LABEL,
    groups_payload,
)
from app.screen import (
    ScreenUniverse,
    load_snapshot,
    rebuild_token,
    screen_build,
    universe_for_slug,
)
from app.sources import (
    analyze,
    bind_analyze_timings_sink,
    restore_analyze_timings,
)

dotenv.load_dotenv()

_analyze_logger = logging.getLogger("longmuch.analyze")
_analyze_logger.setLevel(logging.INFO)
if not _analyze_logger.handlers:
    _handler = logging.StreamHandler(sys.stdout)
    _handler.setFormatter(logging.Formatter("%(message)s"))
    _analyze_logger.addHandler(_handler)
_analyze_logger.propagate = False

app = fastapi.FastAPI(title="LongMuch API", version="1.0.0")


def _flag_on(value: str | None) -> bool:
    if value is None:
        return False
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _want_analyze_timings(
    debug: str | None = None,
    timings: str | None = None,
) -> bool:
    if _flag_on(os.environ.get("HAYSTACK_ANALYZE_TIMINGS")):
        return True
    return _flag_on(debug) or _flag_on(timings)

# www.longmuch.com 308-redirects to the apex (Vercel domain redirect), so
# the browser origin is always https://longmuch.com.
_PROD_ORIGINS = [
    "https://longmuch.com",
]
_LOCAL_VERIFY_ORIGINS = [
    *(f"http://127.0.0.1:{p}" for p in range(3457, 3465)),
    *(f"http://localhost:{p}" for p in range(3457, 3465)),
]


def _cors_origins() -> list[str]:
    """Prod + local verify ports; CORS_ORIGINS adds comma-separated extras."""
    origins = list(_PROD_ORIGINS) + list(_LOCAL_VERIFY_ORIGINS)
    extra = (os.environ.get("CORS_ORIGINS") or "").strip()
    if extra:
        for part in extra.split(","):
            origin = part.strip()
            if origin and origin not in origins:
                origins.append(origin)
    return origins


app.add_middleware(
    fastapi.middleware.cors.CORSMiddleware,
    allow_origins=_cors_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def log_analyze_requests(request: fastapi.Request, call_next):
    if not request.url.path.startswith("/analyze/"):
        return await call_next(request)

    request_id = (request.headers.get("x-request-id") or "").strip() or uuid.uuid4().hex
    ticker = request.url.path.removeprefix("/analyze/").split("/")[0].upper()
    timings, token = bind_analyze_timings_sink()
    t0 = time.perf_counter()
    try:
        response = await call_next(request)
    finally:
        restore_analyze_timings(token)

    response.headers["x-request-id"] = request_id
    total_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    stages = {
        "facts_ms": timings.get("facts_ms") if timings else None,
        "metrics_ms": timings.get("metrics_ms") if timings else None,
        "quote_ms": timings.get("quote_ms") if timings else None,
    }
    record = {
        "event": "analyze_request",
        "request_id": request_id,
        "ticker": ticker,
        "status": response.status_code,
        "total_ms": total_ms,
        "cache_hit": timings.get("cache_hit") if timings else None,
        "cache_source": timings.get("cache_source") if timings else None,
        "stages": stages,
    }
    _analyze_logger.info(json.dumps(record, separators=(",", ":")))
    return response


class MetricRow(pydantic.BaseModel):
    metric: str
    values: dict[str, str]
    raw: dict[str, float | None]


class MetricGroup(pydantic.BaseModel):
    id: str
    title: str
    labels: list[str]


class PaybackBlock(pydantic.BaseModel):
    price: float
    oe_per_share_latest: float | None = None
    oe_per_share_5y_avg: float | None = None
    years_at_latest: float | None = None
    years_at_5y_avg: float | None = None
    years_conservative: float | None = None
    conservative_basis: str | None = None
    oe_avg_years: int | None = None
    treasury_years: float | None = None
    pays_back: bool


class Classification(pydantic.BaseModel):
    scheme: Literal["gics", "icb", "sic"]
    sector: str | None = None
    industry: str | None = None
    sic: int | None = None
    sic_description: str | None = None
    link: str | None = None


class Peer(pydantic.BaseModel):
    ticker: str
    name: str | None = None
    # Precomputed peers (#54): latest annual revenue (USD) and its year.
    revenue: float | None = None
    revenue_fy: int | None = None
    sic: int | None = None


class PeerRow(pydantic.BaseModel):
    """One peers-table row (#56): screen snapshot, peer_metrics, or dash."""

    ticker: str
    name: str | None = None
    oe_yield: float | None = None
    oe_per_share: float | None = None
    oe_note: str | None = None
    price: float | None = None
    fy: int | None = None
    price_as_of: str | None = None
    debt: float | None = None
    debt_state: str | None = None
    payback_years: float | None = None
    payback_cons: float | None = None
    payback_basis: str | None = None
    ni_margin: float | None = None
    ni_margin_latest: float | None = None
    ni_margin_cons: float | None = None
    ni_margin_basis: str | None = None
    oe_yield_latest: float | None = None
    oe_yield_cons: float | None = None
    oe_yield_basis: str | None = None
    oe_basis_note: str | None = None
    debt_to_equity: float | None = None
    no_debt: bool | None = None
    years: int | None = None
    current: bool = False
    missing: str | None = None


class Peers(pydantic.BaseModel):
    # gics / sub_industry / industry_group: S&P 1500 or S&P 500 by GICS (#42).
    # icb / icb_sector: US exchange-listed by FTSE Russell ICB (#89).
    # sic / sic3: SEC SIC fallback, 4-digit or widened 3-digit group (#54).
    basis: Literal["gics", "sub_industry", "industry_group", "icb", "icb_sector", "sic", "sic3"]
    group: str
    sub_industry: str
    fallback: bool
    total: int
    peers: list[Peer]
    # Comparison table rows: current ticker first, then peers (#56).
    rows: list[PeerRow] = []
    sic: int | None = None
    reason: str | None = None


class AnalysisResponse(pydantic.BaseModel):
    ticker: str
    company_name: str | None = None
    years: list[str]
    rows: list[MetricRow]
    source: str
    status: str
    message: str
    treasury_label: str
    treasury_dgs30_pct: float | None = None
    treasury_dgs30_as_of: str | None = None
    previous_close: float | None = None
    previous_close_as_of: str | None = None
    fiscal_year_end_prices: dict[str, float] | None = None
    groups: list[MetricGroup]
    schema_version: str | None = None
    labels: list[str] | None = None
    timings: dict[str, Any] | None = None
    cik: str | None = None
    payback: PaybackBlock | None = None
    oe_basis_note: str | None = None
    classification: Classification | None = None
    peers: Peers | None = None


@app.get("/health")
async def health():
    # commit: the git sha Render built (RENDER_GIT_COMMIT); lets the Deploy
    # website workflow confirm Render is live at a given commit (deploy-api
    # job, #21). None locally.
    return {
        "status": "healthy",
        "message": "LongMuch API is running 🚀",
        "commit": os.environ.get("RENDER_GIT_COMMIT") or None,
    }


class ContractResponse(pydantic.BaseModel):
    schema_version: str
    labels: list[str]
    row_count: int
    treasury_label: str
    groups: list[MetricGroup]


@app.get("/contract", response_model=ContractResponse)
async def contract():
    return {
        "schema_version": SCHEMA_VERSION,
        "labels": list(LOCKED_LABELS),
        "row_count": len(LOCKED_LABELS),
        "treasury_label": TREASURY_LABEL,
        "groups": groups_payload(),
    }


def _screen_universe_or_404(screen_name: str) -> ScreenUniverse:
    try:
        return universe_for_slug(screen_name)
    except ValueError as exc:
        raise fastapi.HTTPException(status_code=404, detail="unknown screen") from exc


@app.get("/screen/{screen_name}")
async def screen_snapshot(screen_name: str):
    universe = _screen_universe_or_404(screen_name)
    payload = await fastapi.concurrency.run_in_threadpool(load_snapshot, universe)
    if payload is None:
        raise fastapi.HTTPException(status_code=503, detail="screen snapshot missing")
    return payload


@app.post("/screen/{screen_name}/rebuild")
async def screen_rebuild(
    screen_name: str,
    authorization: str | None = fastapi.Header(default=None),
):
    universe = _screen_universe_or_404(screen_name)
    token = rebuild_token()
    if not token:
        raise fastapi.HTTPException(status_code=403, detail="rebuild disabled")
    expected = f"Bearer {token}"
    if (authorization or "") != expected:
        raise fastapi.HTTPException(status_code=403, detail="unauthorized")
    try:
        payload = await fastapi.concurrency.run_in_threadpool(
            screen_build,
            universe=universe,
            fail_soft=True,
            also_seed=False,
        )
    except Exception as exc:
        raise fastapi.HTTPException(status_code=500, detail=str(exc)) from exc
    return {
        "universe": payload.get("universe"),
        "count": payload.get("count"),
        "skipped": payload.get("skipped"),
        "built_at": payload.get("built_at"),
        "stale": payload.get("stale"),
        "error": payload.get("error"),
    }


@app.get(
    "/analyze/{ticker}",
    response_model=AnalysisResponse,
    response_model_exclude_unset=True,
)
async def analyze_ticker(
    ticker: str,
    debug: str | None = None,
    timings: str | None = None,
):
    include_timings = _want_analyze_timings(debug, timings)
    try:
        payload = await fastapi.concurrency.run_in_threadpool(
            analyze,
            ticker,
            include_timings=include_timings,
        )
    except CompanyfactsBusy as exc:
        raise fastapi.HTTPException(
            status_code=503,
            detail="busy loading SEC data, retry shortly",
            headers={"Retry-After": "2"},
        ) from exc
    except ValueError as exc:
        raise fastapi.HTTPException(status_code=400, detail=str(exc)) from exc
    if len(payload["rows"]) != len(LOCKED_LABELS):
        raise fastapi.HTTPException(status_code=500, detail="metric table incomplete")
    if [r["metric"] for r in payload["rows"]] != list(LOCKED_LABELS):
        raise fastapi.HTTPException(status_code=500, detail="metric labels drifted")
    payload = {
        **payload,
        "groups": groups_payload(),
        "schema_version": SCHEMA_VERSION,
        "labels": list(LOCKED_LABELS),
    }
    return payload


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", "8000")))
