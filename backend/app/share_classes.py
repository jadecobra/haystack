"""Traded-class equivalent share counts for multi-class issuers (#53).

SEC companyfacts drops dimensional XBRL facts, so for issuers that tag share
counts only per class of stock (StatementClassOfStockAxis) there is no
undimensioned share count and OE/share is blank. The per-class facts are in
each 10-K's own XBRL instance. ``refresh_counts`` reads them from SEC EDGAR
(submissions JSON -> 10-K accession -> filing index -> instance XML) and stores
the extracted numbers, with accession provenance, in
``data/share_class_counts.json``. Analyze and the screen read only that seed;
they never fetch filings at request time.

Per fiscal year (labelled by the 10-K's DocumentPeriodEndDate), shares in
the traded class's terms are:

* diluted weighted-average shares of the traded class, when the filing tags
  them, plus other classes' cover-page counts x ratio unless the map says the
  filer's diluted count already includes their conversion; else
* the sum of dei cover-page counts per class x ratio to the traded class.

Ratios and evidence (accession + section) live in ``data/share_classes.json``.
A class without a ratio leaves the year blank with a reason.
"""

from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from datetime import date
from pathlib import Path
from typing import Any

from app.metrics import StatementRow

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
MAP_PATH = DATA_DIR / "share_classes.json"
COUNTS_PATH = DATA_DIR / "share_class_counts.json"

_XBRLI = "{http://www.xbrl.org/2003/instance}"
_XBRLDI = "{http://xbrl.org/2006/xbrldi}"
_CLASS_AXIS = "StatementClassOfStockAxis"
_FLOW_TAGS = {
    "WeightedAverageNumberOfDilutedSharesOutstanding": "diluted",
    "WeightedAverageNumberOfSharesOutstandingBasic": "basic",
    "EarningsPerShareBasic": "eps_basic",
    "EarningsPerShareDiluted": "eps_diluted",
}


def _load(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return raw if isinstance(raw, dict) else {}


def load_map(path: Path | None = None) -> dict[str, Any]:
    return _load(path or MAP_PATH).get("map") or {}


def load_counts(path: Path | None = None) -> dict[str, Any]:
    return _load(path or COUNTS_PATH).get("filings") or {}


def _key(cik: str | int) -> str:
    return str(int(str(cik)))


def _iso(value: str | None) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def parse_instance(xml_bytes: bytes) -> dict[str, Any]:
    """Per-class share facts from one 10-K XBRL instance.

    Keeps dei:EntityCommonStockSharesOutstanding per class (cover page) and,
    for the fiscal-year duration ending on DocumentPeriodEndDate, per-class
    weighted-average shares and EPS. Facts with any non-class dimension are
    ignored. An undimensioned cover count is stored under "" (single class).
    """
    root = ET.fromstring(xml_bytes)
    contexts: dict[str, tuple[str | None, str | None, str | None, bool]] = {}
    for ctx_el in root.iter(_XBRLI + "context"):
        period = ctx_el.find(_XBRLI + "period")
        if period is None:
            continue
        ctx_start = period.findtext(_XBRLI + "startDate")
        ctx_end = period.findtext(_XBRLI + "endDate") or period.findtext(_XBRLI + "instant")
        members = [(m.get("dimension") or "", (m.text or "").strip()) for m in ctx_el.iter(_XBRLDI + "explicitMember")]
        typed = list(ctx_el.iter(_XBRLDI + "typedMember"))
        classes = [v for d, v in members if d.endswith(_CLASS_AXIS)]
        has_other = bool(typed) or any(not d.endswith(_CLASS_AXIS) for d, _ in members)
        contexts[ctx_el.get("id") or ""] = (ctx_start, ctx_end, classes[0] if classes else "", has_other or len(classes) > 1)
    period_end: str | None = None
    for el in root:
        if el.tag.endswith("}DocumentPeriodEndDate") and el.text:
            period_end = el.text.strip()
            break
    pe = _iso(period_end)
    out: dict[str, Any] = {"period_end": period_end, "cover": {}, "cover_date": None}
    for name in _FLOW_TAGS.values():
        out[name] = {}
    for el in root:
        local = el.tag.rsplit("}", 1)[-1]
        if local != "EntityCommonStockSharesOutstanding" and local not in _FLOW_TAGS:
            continue
        ctx_info = contexts.get(el.get("contextRef") or "")
        if ctx_info is None or ctx_info[3] or el.text is None:
            continue
        start, end, cls, _ = ctx_info
        try:
            val = float(el.text.strip())
        except ValueError:
            continue
        if local == "EntityCommonStockSharesOutstanding":
            out["cover"][cls] = val
            out["cover_date"] = end
            continue
        s, e = _iso(start), _iso(end)
        if s is None or e is None or pe is None or e != pe or not 300 <= (e - s).days <= 380:
            continue
        out[_FLOW_TAGS[local]][cls] = val
    return out


def _sec_get(url: str) -> Any:
    import httpx

    from app import edgar

    edgar._rate_gate()
    headers = {"User-Agent": edgar.sec_user_agent(), "Accept-Encoding": "gzip, deflate"}
    with httpx.Client(timeout=120.0, headers=headers, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        return resp


def _recent_10k(cik: str, *, limit: int) -> list[tuple[str, str]]:
    """(accession, form) for the newest ``limit`` 10-K, 10-K/A, and 10-KT rows."""
    sub = _sec_get(f"https://data.sec.gov/submissions/CIK{int(cik):010d}.json").json()
    pages = [(sub.get("filings") or {}).get("recent") or {}]
    rows: list[tuple[str, str]] = []
    older = [f.get("name") for f in (sub.get("filings") or {}).get("files") or [] if f.get("name")]
    while pages:
        page = pages.pop(0)
        rows += [
            (page["accessionNumber"][i], page["form"][i])
            for i in range(len(page.get("form") or []))
            if page["form"][i] in ("10-K", "10-K/A", "10-KT")
        ]
        if len(rows) < limit and older:
            pages.append(_sec_get(f"https://data.sec.gov/submissions/{older.pop(0)}").json())
    return rows[:limit]


def _instance_name(cik: str, accn_nodash: str) -> str | None:
    idx = _sec_get(f"https://www.sec.gov/Archives/edgar/data/{cik}/{accn_nodash}/index.json").json()
    names = [i.get("name", "") for i in (idx.get("directory") or {}).get("item") or []]
    xmls = [
        n for n in names
        if n.endswith(".xml") and n != "FilingSummary.xml"
        and not any(n.endswith(s) for s in ("_cal.xml", "_def.xml", "_lab.xml", "_pre.xml"))
    ]
    htm = [n for n in xmls if n.endswith("_htm.xml")]
    return (htm or xmls or [None])[0]


def _store_instance(cik: str, accn: str, form: str) -> dict[str, Any] | None:
    nodash = accn.replace("-", "")
    name = _instance_name(cik, nodash)
    if not name:
        return None
    facts = parse_instance(_sec_get(f"https://www.sec.gov/Archives/edgar/data/{cik}/{nodash}/{name}").content)
    return {"form": form, "instance": name, **facts}


def refresh_counts(
    path: Path | None = None,
    *,
    limit: int = 12,
    ciks: list[str] | None = None,
) -> dict[str, Any]:
    """Fetch per-class counts for mapped issuers' 10-Ks not yet in the seed.

    ``ciks`` limits the fetch to those mapped issuers. Unmapped CIKs are skipped.
    """
    path = path or COUNTS_PATH
    seed = _load(path)
    filings: dict[str, Any] = seed.get("filings") or {}
    wanted = {_key(c) for c in ciks} if ciks is not None else None
    added: list[str] = []
    for cik, entry in load_map().items():
        if wanted is not None and cik not in wanted:
            continue
        have = filings.setdefault(cik, {})
        for accn, form in _recent_10k(cik, limit=limit):
            if accn in have:
                continue
            stored = _store_instance(cik, accn, form)
            if stored is None:
                continue
            have[accn] = stored
            added.append(f"{entry.get('ticker')}:{accn}")
    payload = {
        "note": "Per-class share facts extracted from each 10-K XBRL instance (#53). "
        "Generated by `longmuch share-classes-refresh`; do not hand-edit.",
        "filings": filings,
    }
    path.write_text(json.dumps(payload, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    return {"added": added}


def fetch_filings(cik: str, *, limit: int = 12) -> dict[str, Any]:
    """Per-accession class facts for one CIK. Does not read or write the seed."""
    out: dict[str, Any] = {}
    for accn, form in _recent_10k(cik, limit=limit):
        stored = _store_instance(cik, accn, form)
        if stored is not None:
            out[accn] = stored
    return out


def _class_keys(filing: dict[str, Any]) -> set[str]:
    found: set[str] = set()
    for bucket in ("cover", "basic", "diluted", "eps_basic", "eps_diluted"):
        found.update(k for k in (filing.get(bucket) or {}) if k)
    return found


def draft_entry(ticker: str, filings: dict[str, Any]) -> dict[str, Any]:
    """Draft map entry from instance facts.

    The traded class is a Common Class A member when that member has EPS or
    diluted shares, otherwise the economic class with the most diluted years.
    A class with no EPS and no diluted shares is an ``ignore_classes`` candidate.
    Another economic class gets ``eps_basic_ratio``.
    """
    eps_years: dict[str, int] = {}
    dil_years: dict[str, int] = {}
    seen: set[str] = set()
    for filing in filings.values():
        if not isinstance(filing, dict):
            continue
        seen |= _class_keys(filing)
        for cls in filing.get("eps_basic") or {}:
            if cls:
                eps_years[cls] = eps_years.get(cls, 0) + 1
        for cls in filing.get("diluted") or {}:
            if cls:
                dil_years[cls] = dil_years.get(cls, 0) + 1
    economic = [c for c in seen if eps_years.get(c) or dil_years.get(c)]
    if not economic:
        # Cover-only class axis (no per-class EPS). The traded class is the
        # largest cover count. Smaller classes with no EPS stay ignore candidates.
        cover_max: dict[str, float] = {}
        for filing in filings.values():
            if not isinstance(filing, dict):
                continue
            for cls, val in (filing.get("cover") or {}).items():
                if cls and val:
                    cover_max[cls] = max(cover_max.get(cls, 0.0), float(val))
        if not cover_max:
            return {"ticker": ticker, "error": "no class with EPS or diluted shares", "classes_seen": sorted(seen)}
        traded = max(cover_max, key=lambda c: (cover_max[c], c))
        ignore = sorted(c for c in cover_max if c != traded)
        return {
            "ticker": ticker,
            "traded_class": traded,
            "ignore_classes": ignore,
            "ratios": {traded: {"ratio": 1}},
            "diluted_includes_other_classes": False,
            "diluted_evidence": (
                "No per-class EPS or diluted shares. The traded class is the largest cover-page count. "
                "Other cover classes have no EPS, so they are ignore_classes."
            ),
            "classes_seen": sorted(seen),
        }
    def _size(cls: str) -> float:
        best = 0.0
        for filing in filings.values():
            if not isinstance(filing, dict):
                continue
            val = (filing.get("diluted") or {}).get(cls) or (filing.get("basic") or {}).get(cls) or 0
            best = max(best, float(val or 0))
        return best
    traded = max(economic, key=lambda c: (_size(c), dil_years.get(c, 0), eps_years.get(c, 0)))
    ignore = sorted(c for c in seen if c not in economic)
    ratios: dict[str, Any] = {traded: {"ratio": 1}}
    for cls in sorted(economic):
        if cls == traded:
            continue
        ratios[cls] = {
            "ratio": "eps_basic_ratio",
            "evidence": (
                "Per-class basic EPS on StatementClassOfStockAxis. "
                "The ratio is that class's basic EPS divided by the traded class's basic EPS."
            ),
        }
    mode = _draft_diluted_mode(traded, ignore, filings)
    latest = max(filings, default="")
    return {
        "ticker": ticker,
        "traded_class": traded,
        "ignore_classes": ignore,
        "ratios": ratios,
        "diluted_includes_other_classes": mode,
        "diluted_evidence": (
            f"Draft from 10-K instances through {latest}. "
            "Classes with no EPS and no diluted shares are ignore_classes. "
            "diluted_includes_other_classes is true when the traded-class diluted count "
            "already covers the other economic classes, and false when those classes are added at eps_basic_ratio."
        ),
        "classes_seen": sorted(seen),
    }


def _draft_diluted_mode(traded: str, ignore: list[str], filings: dict[str, Any]) -> bool | str:
    ignored = set(ignore)
    checks: list[bool] = []
    for filing in filings.values():
        if not isinstance(filing, dict):
            continue
        diluted = (filing.get("diluted") or {}).get(traded)
        if not diluted:
            continue
        basic = filing.get("basic") or {}
        eps = filing.get("eps_basic") or {}
        den = eps.get(traded)
        converted = 0.0
        blocked = False
        for cls, count in basic.items():
            if not cls or cls == traded or cls in ignored or not count:
                continue
            num = eps.get(cls)
            if not num or not den:
                blocked = True
                break
            converted += float(count) * (float(num) / float(den))
        if blocked:
            continue
        base = float(basic.get(traded) or 0.0)
        checks.append(float(diluted) + 1 >= base + converted)
    if not checks:
        return True
    if all(checks):
        return True
    if not any(checks):
        return False
    return "auto"


def propose(ciks: list[str], *, limit: int = 12) -> dict[str, Any]:
    """Draft map entries for CIKs. Prints nothing. Does not write the map or the seed."""
    drafts: dict[str, Any] = {}
    for cik in ciks:
        key = _key(cik)
        sub = _sec_get(f"https://data.sec.gov/submissions/CIK{int(key):010d}.json").json()
        tickers = sub.get("tickers") or []
        ticker = str(tickers[0]) if tickers else key
        drafts[key] = draft_entry(ticker, fetch_filings(key, limit=limit))
    return drafts


def ni_years_without_shares(statements: dict[int, StatementRow]) -> list[int]:
    """Fiscal years that have net income and no share count."""
    return sorted(
        year
        for year, stmt in statements.items()
        if stmt.get("net_income") is not None and not stmt.get("shares")
    )


def _ratio(entry: dict[str, Any], cls: str, filing: dict[str, Any]) -> float | None:
    spec = (entry.get("ratios") or {}).get(cls)
    if isinstance(spec, dict):
        spec = spec.get("ratio")
    if isinstance(spec, (int, float)):
        return float(spec)
    if spec == "eps_basic_ratio":
        eps = filing.get("eps_basic") or {}
        num, den = eps.get(cls), eps.get(entry.get("traded_class"))
        if num and den:
            return float(num) / float(den)
    return None


def equivalent_shares(entry: dict[str, Any], filing: dict[str, Any]) -> tuple[float | None, str]:
    """(traded-class equivalent shares, method or blank reason) for one 10-K.

    Other classes count at their per-class weighted-average basic shares
    when the filing tags them, else their cover-page count, times the ratio.
    ``diluted_includes_other_classes``: true (filer's diluted traded-class
    count is as-converted), false, or "auto" (as-converted only when that
    count already covers basic traded + converted other classes, i.e. not an
    anti-dilutive loss year).
    """
    traded = entry.get("traded_class") or ""
    ignore = set(entry.get("ignore_classes") or [])
    cover = {k: v for k, v in (filing.get("cover") or {}).items() if v and k not in ignore}
    diluted = (filing.get("diluted") or {}).get(traded)
    # Weighted per-class basic counts only pair with a weighted diluted count;
    # the cover-page path stays all point-in-time cover counts.
    basic = (filing.get("basic") or {}) if diluted else {}
    others: dict[str, float] = {}
    for cls in set(cover) | set(basic):
        if cls in ("", traded) or cls in ignore or cls not in (entry.get("ratios") or {}) and cls not in cover:
            continue
        count = basic.get(cls) or cover.get(cls)
        if count:
            others[cls] = float(count)
    converted = 0.0
    missing: str | None = None
    for cls, count in others.items():
        r = _ratio(entry, cls, filing)
        if r is None:
            missing = missing or cls
            continue
        converted += count * r
    mode = entry.get("diluted_includes_other_classes")
    if diluted:
        diluted = float(diluted)
        if mode == "auto":
            base = float((filing.get("basic") or {}).get(traded) or 0.0)
            mode = missing is None and diluted >= base + converted
        if mode is True:
            return diluted, "diluted traded class (as-converted by filer)"
        if missing:
            return None, f"no conversion ratio for {missing}: {_reason(entry, missing)}"
        return diluted + converted, (
            "diluted traded class + other classes x ratio" if others else "diluted traded class"
        )
    if missing:
        return None, f"no conversion ratio for {missing}: {_reason(entry, missing)}"
    single = cover.get(traded) or cover.get("")
    if not single and not others:
        return None, "no per-class share counts in the 10-K XBRL"
    return float(single or 0.0) + converted, "cover-page counts x ratio"


def _reason(entry: dict[str, Any], cls: str) -> str:
    spec = (entry.get("ratios") or {}).get(cls)
    if isinstance(spec, dict) and spec.get("reason"):
        return str(spec["reason"])
    return "class not in data/share_classes.json"


def shares_by_year(cik: str | int) -> dict[int, tuple[float | None, str, str]]:
    """{fiscal year: (shares, method or reason, accession)} for a mapped issuer."""
    from app.edgar import fiscal_year_label

    key = _key(cik)
    entry = load_map().get(key)
    if not entry:
        return {}
    out: dict[int, tuple[float | None, str, str]] = {}
    filings = load_counts().get(key) or {}
    # Older accessions first so an amendment/later filing for the same year wins.
    for accn in sorted(filings, key=lambda a: str(filings[a].get("period_end") or "")):
        filing = filings[accn]
        end = _iso(filing.get("period_end"))
        if end is None or str(filing.get("form")) == "10-KT":
            continue
        shares, how = equivalent_shares(entry, filing)
        out[fiscal_year_label(end)] = (shares, how, accn)
    return out


def apply(cik: str | int, statements: dict[int, StatementRow]) -> None:
    """Fill ``shares`` for years companyfacts left blank; note blanks' reasons."""
    by_year = shares_by_year(cik)
    counts = load_counts().get(_key(cik)) or {}
    for year, stmt in statements.items():
        if stmt.get("shares") is not None or year not in by_year:
            continue
        shares, how, accn = by_year[year]
        if shares is not None and shares > 0:
            stmt["shares"] = shares
            stmt["shares_source"] = f"{how}; 10-K {accn}"
            filing = counts.get(accn) or {}
            stmt["shares_basis_date"] = _iso(filing.get("cover_date")) or _iso(
                filing.get("period_end")
            )
        else:
            stmt["shares_note"] = f"{how} (10-K {accn})"
