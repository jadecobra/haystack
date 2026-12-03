"""Shared ticker normalization and share-class candidate generation."""

from __future__ import annotations

_SEPARATORS = (".", "-", "/")


def ticker_candidates(ticker: str) -> list[str]:
    """Return uppercase ticker and deduplicated ``.``/``-``/``/`` share-class variants."""
    symbol = str(ticker).upper().strip()
    if not symbol:
        return []
    candidates = [symbol]
    for sep in _SEPARATORS:
        if sep not in symbol:
            continue
        for alt_sep in _SEPARATORS:
            if alt_sep == sep:
                continue
            alt = symbol.replace(sep, alt_sep)
            if alt not in candidates:
                candidates.append(alt)
    return candidates
