from __future__ import annotations

import os
import threading
import unittest
from typing import Any
from unittest.mock import patch

from app import edgar


def _sample_companyfacts(seed: int, fact_count: int) -> dict[str, Any]:
    rows = [
        {
            "val": float(seed * 1000 + i),
            "fy": 2015 + (i % 10),
            "fp": "FY",
            "form": "10-K",
            "filed": f"{2016 + (i % 10)}-02-01",
            "end": f"{2015 + (i % 10)}-12-31",
            "accn": f"0000320193-26-{i:06d}",
        }
        for i in range(fact_count)
    ]
    return {
        "cik": seed,
        "entityName": f"Company {seed}",
        "facts": {"us-gaap": {"Revenues": {"units": {"USD": rows}}}},
    }


class MemCacheByteBudgetTests(unittest.TestCase):
    def setUp(self) -> None:
        self._saved_cache = edgar._mem_cache
        edgar._mem_cache = edgar._CompanyfactsMemCache(
            max_bytes=400,
            ttl_s=edgar._CACHE_TTL_S,
            size_fn=lambda payload: int(payload["bytes"]),
        )

    def tearDown(self) -> None:
        edgar._mem_cache = self._saved_cache

    def test_lru_eviction_and_read_hit_promotion(self) -> None:
        cache = edgar._CompanyfactsMemCache(
            max_bytes=300,
            ttl_s=edgar._CACHE_TTL_S,
            size_fn=lambda _: 100,
        )
        base = 1_700_000_000.0
        for i in range(5):
            self.assertTrue(cache.put(f"{i:010d}", {"i": i}, now=base + i))

        self.assertEqual(len(cache), 3)
        self.assertEqual(cache.total_bytes, 300)
        self.assertNotIn("0000000000", cache)
        self.assertNotIn("0000000001", cache)
        self.assertEqual(list(cache.keys()), ["0000000002", "0000000003", "0000000004"])

        self.assertEqual(cache.get("0000000002", now=base + 10), {"i": 2})
        self.assertTrue(cache.put("0000000005", {"i": 5}, now=base + 11))

        self.assertEqual(len(cache), 3)
        self.assertEqual(cache.total_bytes, 300)
        self.assertNotIn("0000000003", cache)
        self.assertEqual(cache.get("0000000002", now=base + 12), {"i": 2})
        self.assertEqual(list(cache.keys()), ["0000000004", "0000000005", "0000000002"])

    def test_variable_sized_payloads_enforce_exact_byte_budget(self) -> None:
        cache = edgar._CompanyfactsMemCache(
            max_bytes=250,
            ttl_s=edgar._CACHE_TTL_S,
            size_fn=lambda payload: int(payload["bytes"]),
        )
        base = 1_700_000_000.0

        self.assertTrue(cache.put("a", {"bytes": 100}, now=base))
        self.assertTrue(cache.put("b", {"bytes": 120}, now=base + 1))
        self.assertEqual(cache.total_bytes, 220)

        self.assertTrue(cache.put("c", {"bytes": 140}, now=base + 2))
        self.assertEqual(list(cache.keys()), ["c"])
        self.assertEqual(cache.total_bytes, 140)

        self.assertTrue(cache.put("d", {"bytes": 110}, now=base + 3))
        self.assertEqual(list(cache.keys()), ["c", "d"])
        self.assertEqual(cache.total_bytes, 250)

    def test_real_estimator_enforces_multi_kb_byte_budget(self) -> None:
        large_a = _sample_companyfacts(1, 160)
        large_b = _sample_companyfacts(2, 160)
        small_c = _sample_companyfacts(3, 12)

        size_a = edgar._estimate_payload_bytes(large_a)
        size_b = edgar._estimate_payload_bytes(large_b)
        size_c = edgar._estimate_payload_bytes(small_c)

        self.assertGreater(size_a, 10_000)
        self.assertGreater(size_b, 10_000)
        self.assertLess(size_c, min(size_a, size_b))

        max_bytes = max(size_a, size_b) + size_c
        cache = edgar._CompanyfactsMemCache(max_bytes=max_bytes, ttl_s=edgar._CACHE_TTL_S)
        base = 1_700_000_000.0

        self.assertTrue(cache.put("0000000001", large_a, now=base))
        self.assertEqual(cache.total_bytes, size_a)

        self.assertTrue(cache.put("0000000002", large_b, now=base + 1))
        self.assertNotIn("0000000001", cache)
        self.assertIn("0000000002", cache)
        self.assertEqual(cache.total_bytes, size_b)

        self.assertTrue(cache.put("0000000003", small_c, now=base + 2))
        self.assertEqual(list(cache.keys()), ["0000000002", "0000000003"])
        self.assertEqual(cache.total_bytes, size_b + size_c)
        self.assertLessEqual(cache.total_bytes, max_bytes)

    def test_estimate_payload_bytes_deduplicates_shared_containers(self) -> None:
        shared = [{"val": i} for i in range(50)]
        single = edgar._estimate_payload_bytes({"rows": [shared]})
        doubled = edgar._estimate_payload_bytes({"rows": [shared, shared]})
        self.assertLess(doubled - single, 128)

    def test_overwrite_updates_total_bytes_without_double_counting(self) -> None:
        cache = edgar._CompanyfactsMemCache(
            max_bytes=200,
            ttl_s=edgar._CACHE_TTL_S,
            size_fn=lambda payload: int(payload["bytes"]),
        )
        base = 1_700_000_000.0

        self.assertTrue(cache.put("a", {"bytes": 100}, now=base))
        self.assertTrue(cache.put("b", {"bytes": 100}, now=base + 1))
        self.assertEqual(cache.total_bytes, 200)

        self.assertTrue(cache.put("a", {"bytes": 80}, now=base + 2))
        self.assertEqual(cache.total_bytes, 180)
        self.assertIn("b", cache)
        self.assertEqual(cache.get("a", now=base + 3), {"bytes": 80})

        self.assertTrue(cache.put("b", {"bytes": 150}, now=base + 4))
        self.assertNotIn("a", cache)
        self.assertEqual(list(cache.keys()), ["b"])
        self.assertEqual(cache.total_bytes, 150)

    def test_oversized_payload_rejected_without_evicting_warm_entries(self) -> None:
        cache = edgar._CompanyfactsMemCache(
            max_bytes=200,
            ttl_s=edgar._CACHE_TTL_S,
            size_fn=lambda payload: int(payload["bytes"]),
        )
        base = 1_700_000_000.0

        self.assertTrue(cache.put("a", {"bytes": 100}, now=base))
        self.assertTrue(cache.put("b", {"bytes": 100}, now=base + 1))

        self.assertFalse(cache.put("c", {"bytes": 250}, now=base + 2))
        self.assertEqual(list(cache.keys()), ["a", "b"])
        self.assertEqual(cache.total_bytes, 200)

        self.assertFalse(cache.put("a", {"bytes": 250}, now=base + 3))
        self.assertNotIn("a", cache)
        self.assertEqual(list(cache.keys()), ["b"])
        self.assertEqual(cache.total_bytes, 100)

    def test_zero_budget_disables_caching_and_invalid_sizes_raise(self) -> None:
        with self.assertRaises(ValueError):
            edgar._CompanyfactsMemCache(max_bytes=-1, ttl_s=edgar._CACHE_TTL_S)

        def fail_if_called(_payload: Any) -> int:
            raise AssertionError("size_fn must not run when max_bytes == 0")

        cache = edgar._CompanyfactsMemCache(
            max_bytes=0,
            ttl_s=edgar._CACHE_TTL_S,
            size_fn=fail_if_called,
        )
        self.assertFalse(cache.put("a", {"ok": True}, now=1_700_000_000.0))
        self.assertEqual(len(cache), 0)
        self.assertEqual(cache.total_bytes, 0)
        self.assertIsNone(cache.get("a", now=1_700_000_001.0))

        positive_cache = edgar._CompanyfactsMemCache(max_bytes=100, ttl_s=edgar._CACHE_TTL_S)
        with self.assertRaises(ValueError):
            positive_cache.put("a", {"ok": True}, size_bytes=-1)

    def test_ttl_expiry_and_clear_mem_cache_release_bytes(self) -> None:
        stored = 1_700_000_000.0
        self.assertTrue(edgar._mem_cache.put("0000320193", {"bytes": 150}, now=stored))
        self.assertEqual(edgar._mem_cache.total_bytes, 150)

        self.assertIsNone(edgar._mem_cache.get("0000320193", now=stored + edgar._CACHE_TTL_S))
        self.assertEqual(len(edgar._mem_cache), 0)
        self.assertEqual(edgar._mem_cache.total_bytes, 0)

        self.assertTrue(edgar._mem_cache.put("0000000001", {"bytes": 120}, now=stored))
        self.assertTrue(
            edgar._mem_cache.put(
                "0000000002",
                {"bytes": 80},
                now=stored + edgar._CACHE_TTL_S + 1,
            )
        )
        self.assertEqual(list(edgar._mem_cache.keys()), ["0000000002"])
        self.assertEqual(edgar._mem_cache.total_bytes, 80)

        edgar.clear_mem_cache()
        self.assertEqual(len(edgar._mem_cache), 0)
        self.assertEqual(edgar._mem_cache.total_bytes, 0)

    def test_fetch_companyfacts_enforces_budget_and_ttl(self) -> None:
        edgar._mem_cache = edgar._CompanyfactsMemCache(
            max_bytes=250,
            ttl_s=edgar._CACHE_TTL_S,
            size_fn=lambda payload: int(payload["bytes"]),
        )
        disk_payload = {"entityName": "One", "bytes": 150}
        net_payload = {"entityName": "Two", "bytes": 150}

        with (
            patch("app.edgar._read_disk_cache", side_effect=[disk_payload, None]) as read_disk,
            patch("app.edgar._fetch_companyfacts_uncached", return_value=net_payload) as network,
            patch("app.edgar._write_disk_cache") as write_disk,
        ):
            meta_disk: dict[str, Any] = {}
            self.assertEqual(edgar.fetch_companyfacts("1", meta=meta_disk), disk_payload)
            self.assertEqual(meta_disk["cache_source"], "disk")

            meta_mem: dict[str, Any] = {}
            self.assertEqual(edgar.fetch_companyfacts("1", meta=meta_mem), disk_payload)
            self.assertEqual(meta_mem["cache_source"], "mem")

            meta_net: dict[str, Any] = {}
            self.assertEqual(edgar.fetch_companyfacts("2", meta=meta_net), net_payload)
            self.assertEqual(meta_net["cache_source"], "network")

        self.assertEqual(read_disk.call_count, 2)
        network.assert_called_once_with("0000000002")
        write_disk.assert_called_once_with("0000000002", net_payload)
        self.assertNotIn("0000000001", edgar._mem_cache)
        self.assertIn("0000000002", edgar._mem_cache)
        self.assertEqual(edgar._mem_cache.total_bytes, 150)

    def test_fetch_companyfacts_rejects_expired_memory_hit(self) -> None:
        edgar._mem_cache = edgar._CompanyfactsMemCache(
            max_bytes=250,
            ttl_s=edgar._CACHE_TTL_S,
            size_fn=lambda payload: int(payload["bytes"]),
        )
        key = "0000320193"
        stale = {"entityName": "stale", "bytes": 90}
        fresh = {"entityName": "Apple Inc.", "bytes": 110}
        edgar._mem_cache.put(key, stale, now=1_700_000_000.0)
        with (
            patch("app.edgar.time.time", return_value=1_700_000_000.0 + edgar._CACHE_TTL_S + 5),
            patch("app.edgar._read_disk_cache", return_value=fresh) as read_disk,
            patch("app.edgar._fetch_companyfacts_uncached") as network,
        ):
            meta: dict[str, Any] = {}
            got = edgar.fetch_companyfacts(key, meta=meta)

        self.assertEqual(got, fresh)
        self.assertEqual(meta["cache_source"], "disk")
        self.assertEqual(edgar._mem_cache.total_bytes, 110)
        self.assertEqual(edgar._mem_cache.get(key, now=1_700_000_000.0 + edgar._CACHE_TTL_S + 6), fresh)
        read_disk.assert_called_once_with(key)
        network.assert_not_called()

    def test_fetch_companyfacts_zero_budget_skips_sizing(self) -> None:
        def fail_if_called(_payload: Any) -> int:
            raise AssertionError("measure must not run when max_bytes == 0")

        edgar._mem_cache = edgar._CompanyfactsMemCache(
            max_bytes=0,
            ttl_s=edgar._CACHE_TTL_S,
            size_fn=fail_if_called,
        )
        disk_payload = {"entityName": "Apple Inc."}
        with (
            patch("app.edgar._read_disk_cache", return_value=disk_payload),
            patch("app.edgar._fetch_companyfacts_uncached") as network,
        ):
            meta: dict[str, Any] = {}
            got = edgar.fetch_companyfacts("0000320193", meta=meta)

        self.assertEqual(got, disk_payload)
        self.assertEqual(meta["cache_source"], "disk")
        self.assertEqual(len(edgar._mem_cache), 0)
        self.assertEqual(edgar._mem_cache.total_bytes, 0)
        network.assert_not_called()

    def test_parse_mem_cache_max_bytes(self) -> None:
        self.assertEqual(
            edgar._parse_mem_cache_max_bytes(None),
            edgar._MEM_CACHE_DEFAULT_HEAP_BYTES,
        )
        self.assertEqual(
            edgar._parse_mem_cache_max_bytes(""),
            edgar._MEM_CACHE_DEFAULT_HEAP_BYTES,
        )
        self.assertEqual(
            edgar._parse_mem_cache_max_bytes("  \t\n "),
            edgar._MEM_CACHE_DEFAULT_HEAP_BYTES,
        )
        self.assertEqual(edgar._parse_mem_cache_max_bytes("0"), 0)
        self.assertEqual(edgar._parse_mem_cache_max_bytes("1048576"), 1_048_576)
        self.assertEqual(edgar._parse_mem_cache_max_bytes(" 4096 "), 4096)

        for bad in ("-1", "-100", "abc", "12.5", "10MB"):
            with self.subTest(raw=bad), self.assertRaises(ValueError):
                edgar._parse_mem_cache_max_bytes(bad)

    def test_env_var_budget_end_to_end_with_default_cache(self) -> None:
        payload_a = _sample_companyfacts(1, 160)
        payload_b = _sample_companyfacts(2, 160)
        payload_big = _sample_companyfacts(3, 400)

        size_a = edgar._estimate_payload_bytes(payload_a)
        size_b = edgar._estimate_payload_bytes(payload_b)
        size_big = edgar._estimate_payload_bytes(payload_big)
        budget = max(size_a, size_b) + 512

        self.assertLessEqual(size_a, budget)
        self.assertLessEqual(size_b, budget)
        self.assertGreater(size_a + size_b, budget)
        self.assertGreater(size_big, budget)

        edgar._mem_cache = edgar._CompanyfactsMemCache()
        with (
            patch.dict(os.environ, {edgar._MEM_CACHE_BYTES_ENV: str(budget)}),
            patch(
                "app.edgar._read_disk_cache",
                side_effect=[payload_a, payload_b, payload_big, payload_b],
            ),
            patch("app.edgar._fetch_companyfacts_uncached") as network,
        ):
            meta_a: dict[str, Any] = {}
            self.assertEqual(edgar.fetch_companyfacts("1", meta=meta_a), payload_a)
            self.assertEqual(meta_a["cache_source"], "disk")
            self.assertEqual(edgar._mem_cache.total_bytes, size_a)

            meta_b: dict[str, Any] = {}
            self.assertEqual(edgar.fetch_companyfacts("2", meta=meta_b), payload_b)
            self.assertEqual(meta_b["cache_source"], "disk")
            self.assertNotIn("0000000001", edgar._mem_cache)
            self.assertIn("0000000002", edgar._mem_cache)
            self.assertEqual(edgar._mem_cache.total_bytes, size_b)
            self.assertLessEqual(edgar._mem_cache.total_bytes, budget)

            meta_big: dict[str, Any] = {}
            self.assertEqual(edgar.fetch_companyfacts("3", meta=meta_big), payload_big)
            self.assertEqual(meta_big["cache_source"], "disk")
            self.assertNotIn("0000000003", edgar._mem_cache)
            self.assertIn("0000000002", edgar._mem_cache)
            self.assertEqual(edgar._mem_cache.total_bytes, size_b)
            self.assertLessEqual(edgar._mem_cache.total_bytes, budget)

            meta_warm: dict[str, Any] = {}
            self.assertEqual(edgar.fetch_companyfacts("2", meta=meta_warm), payload_b)
            self.assertEqual(meta_warm["cache_source"], "mem")

            with patch.dict(os.environ, {edgar._MEM_CACHE_BYTES_ENV: "0"}):
                meta_zero: dict[str, Any] = {}
                self.assertEqual(edgar.fetch_companyfacts("2", meta=meta_zero), payload_b)
                self.assertEqual(meta_zero["cache_source"], "disk")
                self.assertEqual(len(edgar._mem_cache), 0)
                self.assertEqual(edgar._mem_cache.total_bytes, 0)

        network.assert_not_called()

    def test_fetch_companyfacts_coalesces_concurrent_requests_and_cleans_up_errors(self) -> None:
        edgar._mem_cache = edgar._CompanyfactsMemCache(
            max_bytes=1024,
            ttl_s=edgar._CACHE_TTL_S,
            size_fn=lambda _: 100,
        )
        net_payload = {"entityName": "Apple Inc."}

        def run_wave(
            outcome: dict[str, Any] | RuntimeError,
            *,
            verify_warm_hit: bool = False,
        ) -> tuple[list[tuple[dict[str, Any], dict[str, Any]]], list[RuntimeError]]:
            entered = threading.Event()
            release = threading.Event()
            all_checked = threading.Event()
            orig_get = edgar._mem_cache.get
            get_calls = 0
            results: list[tuple[dict[str, Any], dict[str, Any]]] = []
            errors: list[RuntimeError] = []
            results_lock = threading.Lock()

            def counting_get(key: str, now: float | None = None) -> dict[str, Any] | None:
                nonlocal get_calls
                get_calls += 1
                if get_calls == 4:
                    all_checked.set()
                return orig_get(key, now)

            def fake_uncached(_key: str) -> dict[str, Any]:
                entered.set()
                self.assertTrue(release.wait(timeout=5))
                if isinstance(outcome, BaseException):
                    raise outcome
                return outcome

            def worker(barrier: threading.Barrier | None = None) -> None:
                if barrier is not None:
                    barrier.wait(timeout=5)
                meta: dict[str, Any] = {}
                try:
                    got = edgar.fetch_companyfacts("320193", meta=meta)
                    with results_lock:
                        results.append((got, meta))
                except RuntimeError as exc:
                    with results_lock:
                        errors.append(exc)

            with (
                patch("app.edgar._read_disk_cache", return_value=None),
                patch("app.edgar._write_disk_cache"),
                patch.object(edgar._mem_cache, "get", side_effect=counting_get),
                patch(
                    "app.edgar._fetch_companyfacts_uncached",
                    side_effect=fake_uncached,
                ) as network,
            ):
                leader = threading.Thread(target=worker)
                leader.start()
                self.assertTrue(entered.wait(timeout=5))

                waiter_barrier = threading.Barrier(3)
                waiters = [
                    threading.Thread(target=worker, args=(waiter_barrier,))
                    for _ in range(3)
                ]
                for thread in waiters:
                    thread.start()

                self.assertTrue(all_checked.wait(timeout=5))
                with edgar._lock:
                    pass
                release.set()

                leader.join(timeout=5)
                for thread in waiters:
                    thread.join(timeout=5)

                network.assert_called_once_with("0000320193")
                if verify_warm_hit:
                    meta_after: dict[str, Any] = {}
                    self.assertIs(edgar.fetch_companyfacts("320193", meta=meta_after), net_payload)
                    self.assertEqual(meta_after["cache_source"], "mem")
                    network.assert_called_once_with("0000320193")

            return results, errors

        results, errors = run_wave(net_payload, verify_warm_hit=True)
        self.assertEqual(errors, [])
        self.assertEqual(len(results), 4)
        for got, meta in results:
            self.assertIs(got, net_payload)
            self.assertEqual(meta["cache_source"], "network")
        self.assertEqual(edgar._inflight, {})

        edgar.clear_mem_cache()
        err_results, err_list = run_wave(RuntimeError("sec down"))
        self.assertEqual(err_results, [])
        self.assertEqual(len(err_list), 4)
        self.assertTrue(
            all(isinstance(exc, RuntimeError) and str(exc) == "sec down" for exc in err_list)
        )
        self.assertEqual(edgar._inflight, {})
        self.assertEqual(len(edgar._mem_cache), 0)


if __name__ == "__main__":
    unittest.main()
