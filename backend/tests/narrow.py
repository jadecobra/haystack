from __future__ import annotations


def number(value: object) -> float:
    assert isinstance(value, int | float), value
    return float(value)
