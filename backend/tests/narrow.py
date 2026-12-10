from __future__ import annotations


def number(value: object, msg: object = None) -> float:
    assert isinstance(value, int | float), (msg, value)
    return float(value)
