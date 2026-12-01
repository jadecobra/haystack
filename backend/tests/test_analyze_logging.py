import json
import os
import unittest
from unittest import mock

import fastapi.testclient

from app.main import app


class AnalyzeLoggingTests(unittest.TestCase):
    def setUp(self):
        self.client = fastapi.testclient.TestClient(app)

    def test_analyze_logs_one_json_line_with_request_id_and_stages(self):
        with (
            mock.patch.dict(os.environ, {"HAYSTACK_PREFER_FIXTURE": "1"}),
            self.assertLogs("longmuch.analyze", level="INFO") as logs,
        ):
            response = self.client.get(
                "/analyze/AAPL",
                headers={"X-Request-ID": "req-abc-123", "Cookie": "secret=1"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers.get("x-request-id"), "req-abc-123")
        self.assertEqual(len(logs.records), 1)
        payload = json.loads(logs.records[0].getMessage())
        self.assertEqual(payload["request_id"], "req-abc-123")
        self.assertEqual(payload["ticker"], "AAPL")
        self.assertEqual(payload["status"], 200)
        self.assertIsInstance(payload["total_ms"], (int, float))
        stages = payload["stages"]
        for key in ("facts_ms", "metrics_ms", "quote_ms"):
            self.assertIn(key, stages)
            self.assertIsInstance(stages[key], (int, float))
        raw_line = logs.records[0].getMessage()
        self.assertNotIn("secret=1", raw_line)
        self.assertNotIn("Apple Inc.", raw_line)

    def test_analyze_generates_request_id_and_logs_errors(self):
        with self.assertLogs("longmuch.analyze", level="INFO") as logs:
            response = self.client.get("/analyze/!!!")

        self.assertEqual(response.status_code, 400)
        req_id = response.headers.get("x-request-id")
        self.assertTrue(req_id)
        self.assertEqual(len(logs.records), 1)
        payload = json.loads(logs.records[0].getMessage())
        self.assertEqual(payload["request_id"], req_id)
        self.assertEqual(payload["status"], 400)
        self.assertIsInstance(payload["total_ms"], (int, float))


if __name__ == "__main__":
    unittest.main()
