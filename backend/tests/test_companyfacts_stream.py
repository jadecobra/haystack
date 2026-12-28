import io
import json
from datetime import date
from pathlib import Path

from app import backtest, edgar


def _sample_companyfacts() -> dict:
    return {
        "cik": 12345,
        "entityName": "Stream Test Corp",
        "facts": {
            "dei": {
                "EntityCommonStockSharesOutstanding": {
                    "units": {
                        "shares": [
                            {
                                "end": "2024-12-31",
                                "val": 1000000,
                                "accn": "0001-25-000001",
                                "fy": 2024,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2025-02-20",
                            },
                            {
                                "end": "2025-03-31",
                                "val": 1005000,
                                "accn": "0001-25-000002",
                                "fy": 2025,
                                "fp": "Q1",
                                "form": "10-Q",
                                "filed": "2025-05-01",
                            },
                        ]
                    }
                },
                "EntityPublicFloat": {
                    "units": {"USD": [{"end": "2024-06-30", "val": 5000000}]}
                },
            },
            "us-gaap": {
                "Revenues": {
                    "units": {
                        "USD": [
                            {
                                "start": "2024-01-01",
                                "end": "2024-12-31",
                                "val": 500,
                                "accn": "0001-25-000001",
                                "fy": 2024,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2025-02-20",
                            },
                            {
                                "start": "2025-01-01",
                                "end": "2025-03-31",
                                "val": 120,
                                "accn": "0001-25-000002",
                                "fy": 2025,
                                "fp": "Q1",
                                "form": "10-Q",
                                "filed": "2025-05-01",
                            },
                        ]
                    }
                },
                "Goodwill": {
                    "units": {
                        "USD": [
                            {
                                "end": "2024-12-31",
                                "val": 42,
                                "accn": "0001-25-000001",
                                "fy": 2024,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2025-02-20",
                            }
                        ]
                    }
                },
                "LongTermDebtMaturitiesRepaymentsOfPrincipalNextTwelveMonths": {
                    "units": {
                        "USD": [
                            {
                                "end": "2024-12-31",
                                "val": 10,
                                "accn": "0001-25-000001",
                                "fy": 2024,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2025-02-20",
                            }
                        ]
                    }
                },
                "InvestmentOwnedBalanceShares": {
                    "units": {
                        "shares": [
                            {
                                "end": "2024-12-31",
                                "val": 999999,
                                "accn": "0001-25-000001",
                                "fy": 2024,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2025-02-20",
                            },
                            {
                                "start": "2024-01-01",
                                "end": "2024-12-31",
                                "val": 888888,
                                "accn": "0001-25-000001",
                                "fy": 2024,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2025-02-20",
                            },
                        ],
                        "USD": [
                            {
                                "end": "2024-12-31",
                                "val": 777777,
                                "accn": "0001-25-000001",
                                "fy": 2024,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2025-02-20",
                            }
                        ],
                    }
                },
                "UnusedCustomTag": {
                    "units": {
                        "USD": [
                            {
                                "start": "2025-01-01",
                                "end": "2025-03-31",
                                "val": 123,
                                "accn": "0001-25-000003",
                                "fy": 2025,
                                "fp": "Q1",
                                "form": "10-Q",
                                "filed": "2025-06-15",
                            }
                        ]
                    }
                },
            },
        },
    }


def _stream(payload: dict) -> dict:
    raw = json.dumps(payload).encode("utf-8")
    return edgar._stream_parse_companyfacts(io.BytesIO(raw))


def test_stream_keeps_required_tags_and_drops_unused():
    streamed = _stream(_sample_companyfacts())
    assert streamed["cik"] == 12345
    assert edgar.entity_name(streamed) == "Stream Test Corp"

    dei = streamed["facts"]["dei"]
    assert list(dei.keys()) == ["EntityCommonStockSharesOutstanding"]
    assert len(dei["EntityCommonStockSharesOutstanding"]["units"]["shares"]) == 2

    gaap = streamed["facts"]["us-gaap"]
    assert "Revenues" in gaap
    assert len(gaap["Revenues"]["units"]["USD"]) == 1
    assert "Goodwill" in gaap
    assert "LongTermDebtMaturitiesRepaymentsOfPrincipalNextTwelveMonths" in gaap
    assert "UnusedCustomTag" not in gaap

    ext_units = gaap["InvestmentOwnedBalanceShares"]["units"]
    assert list(ext_units.keys()) == ["shares"]
    assert len(ext_units["shares"]) == 1
    assert "start" not in ext_units["shares"][0]

    assert edgar.latest_filed(streamed) == date(2025, 6, 15)
    fy_meta = streamed[edgar._FY_META_KEY]
    assert fy_meta["accn_end"]["0001-25-000001"] == "2024-12-31"
    assert fy_meta["accn_fy"]["0001-25-000001"] == 2024
    assert fy_meta["accn_form"]["0001-25-000001"] == "10-K"


def test_filter_companyfacts_by_date_drops_latest_filed():
    streamed = _stream(_sample_companyfacts())
    filtered = backtest.filter_companyfacts_by_date(streamed, date(2025, 3, 1))
    assert edgar._LATEST_FILED_KEY not in filtered
    assert edgar.latest_filed(filtered) == date(2025, 2, 20)


def test_merge_predecessor_facts_merges_streamed_meta():
    succ = _stream(_sample_companyfacts())
    pred_raw = _sample_companyfacts()
    pred_raw["cik"] = 99999
    pred_raw["facts"]["us-gaap"]["UnusedCustomTag"]["units"]["USD"][0][
        "filed"
    ] = "2026-01-10"
    pred_raw["facts"]["us-gaap"]["Revenues"]["units"]["USD"][0][
        "accn"
    ] = "0009-20-000001"
    pred_raw["facts"]["us-gaap"]["Revenues"]["units"]["USD"][0][
        "start"
    ] = "2020-01-01"
    pred_raw["facts"]["us-gaap"]["Revenues"]["units"]["USD"][0]["end"] = "2020-12-31"
    pred_raw["facts"]["us-gaap"]["Revenues"]["units"]["USD"][0]["fy"] = 2020
    pred = _stream(pred_raw)

    merged = edgar.merge_predecessor_facts(succ, pred)
    assert edgar.latest_filed(merged) == date(2026, 1, 10)
    assert "0001-25-000001" in merged[edgar._FY_META_KEY]["accn_end"]
    assert "0009-20-000001" in merged[edgar._FY_META_KEY]["accn_end"]


def test_read_disk_cache_streams_and_write_preserves_raw(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(edgar, "_CACHE_DIR", tmp_path)
    raw = _sample_companyfacts()
    path = edgar._cache_path("12345")
    path.write_text(json.dumps(raw), encoding="utf-8")

    loaded = edgar._read_disk_cache("12345")
    assert loaded is not None
    assert "UnusedCustomTag" not in loaded["facts"]["us-gaap"]

    edgar._write_disk_cache("12345", loaded)
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert "UnusedCustomTag" in on_disk["facts"]["us-gaap"]

    bad_path = edgar._cache_path("54321")
    bad_path.write_text("{not valid json", encoding="utf-8")
    assert edgar._read_disk_cache("54321") is None


def test_stream_handles_integer_overflow_value():
    payload = _sample_companyfacts()
    payload["facts"]["dei"]["EntityPublicFloat"]["units"]["USD"].append(
        {
            "end": "2019-06-28",
            "val": 31354367947000000000,
            "accn": "0001206774-20-001423",
            "fy": 2019,
            "fp": "FY",
            "form": "10-K/A",
            "filed": "2020-04-29",
        }
    )

    streamed = _stream(payload)
    assert streamed["cik"] == 12345
    assert "Revenues" in streamed["facts"]["us-gaap"]
    assert "EntityCommonStockSharesOutstanding" in streamed["facts"]["dei"]
    assert "EntityPublicFloat" not in streamed["facts"]["dei"]
    assert edgar.latest_filed(streamed) == date(2025, 6, 15)
