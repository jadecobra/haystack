import threading
import time

import fastapi.testclient
import pytest

from app import edgar, main


def _restore(monkeypatch, slots: int, wait_s: str) -> None:
    monkeypatch.setattr(edgar, "_load_slots", threading.BoundedSemaphore(slots))
    monkeypatch.setenv(edgar._LOAD_WAIT_ENV, wait_s)
    edgar.clear_mem_cache()


def _stub_io(monkeypatch, loader) -> None:
    monkeypatch.setattr(edgar, "_read_disk_cache", lambda key: None)
    monkeypatch.setattr(edgar, "_write_disk_cache", lambda key, payload: None)
    monkeypatch.setattr(edgar, "_fetch_companyfacts_uncached", loader)


def test_loads_never_exceed_slot_count(monkeypatch):
    _restore(monkeypatch, 2, "10")
    state = {"running": 0, "peak": 0}
    guard = threading.Lock()

    def slow_load(key):
        with guard:
            state["running"] += 1
            state["peak"] = max(state["peak"], state["running"])
        time.sleep(0.05)
        with guard:
            state["running"] -= 1
        return {"cik": key}

    _stub_io(monkeypatch, slow_load)
    threads = [
        threading.Thread(target=edgar.fetch_companyfacts, args=(str(i),))
        for i in range(1, 9)
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert state["peak"] == 2


def test_same_cik_waiters_do_not_take_a_slot(monkeypatch):
    _restore(monkeypatch, 1, "0.05")
    gate = threading.Event()
    calls = []

    def blocked_load(key):
        calls.append(key)
        gate.wait(5)
        return {"cik": key}

    _stub_io(monkeypatch, blocked_load)
    results = []
    threads = [
        threading.Thread(target=lambda: results.append(edgar.fetch_companyfacts("42")))
        for _ in range(3)
    ]
    for t in threads:
        t.start()
    time.sleep(0.3)
    gate.set()
    for t in threads:
        t.join()
    assert len(calls) == 1
    assert len(results) == 3


def test_busy_when_no_slot_frees_in_time(monkeypatch):
    _restore(monkeypatch, 1, "0.05")
    assert edgar._load_slots.acquire(timeout=1)
    try:
        with pytest.raises(edgar.CompanyfactsBusy):
            edgar.fetch_companyfacts("7")
    finally:
        edgar._load_slots.release()


def test_analyze_returns_503_with_retry_after_when_busy(monkeypatch):
    def busy(*_args, **_kwargs):
        raise edgar.CompanyfactsBusy("busy")

    monkeypatch.setattr(main, "analyze", busy)
    resp = fastapi.testclient.TestClient(main.app).get("/analyze/AAPL")
    assert resp.status_code == 503
    assert resp.headers["retry-after"] == "2"


def test_default_max_loads_is_one():
    assert edgar._DEFAULT_MAX_LOADS == 1


def test_statements_cache_hits_copies_and_clears(monkeypatch):
    edgar.clear_mem_cache()
    calls = 0

    def fake_fetch(_cik, *, meta=None):
        nonlocal calls
        calls += 1
        if meta is not None:
            meta["cache_source"] = "network"
        return {"cik": 320193, "entityName": "Test Corp", "facts": {"us-gaap": {}}}

    monkeypatch.setattr(edgar, "resolve_cik", lambda _ticker: "0000320193")
    monkeypatch.setattr(edgar, "fetch_companyfacts", fake_fetch)
    monkeypatch.setattr(edgar, "predecessor_ciks", lambda _cik: [])
    monkeypatch.setattr(
        edgar,
        "map_companyfacts_to_statements",
        lambda _payload, financial=False: ([2024], {2024: {"revenue": 100.0}}),
    )
    monkeypatch.setattr("app.share_classes.apply", lambda _cik, _st: None)
    monkeypatch.setattr("app.quote.recent_splits", lambda _ticker: [])

    meta1: dict[str, object] = {}
    years1, st1, cik1, name1 = edgar.statements_for_ticker("TEST", meta=meta1)
    assert calls == 1
    assert meta1["cache_source"] == "network"
    assert years1 == [2024]
    assert cik1 == "0000320193"
    assert name1 == "Test Corp"

    years1.append(2025)
    st1[2024]["revenue"] = 999.0

    meta2: dict[str, object] = {}
    years2, st2, _cik2, _name2 = edgar.statements_for_ticker("test", meta=meta2)
    assert calls == 1
    assert meta2["cache_source"] == "mem"
    assert years2 == [2024]
    assert st2[2024]["revenue"] == 100.0

    edgar.clear_mem_cache()
    edgar.statements_for_ticker("TEST")
    assert calls == 2
