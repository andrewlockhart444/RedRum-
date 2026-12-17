import json
import unittest
from datetime import date
from unittest.mock import patch

from baseline import fetch_day
from sessions import bounds, slots


class BaselineTests(unittest.TestCase):
    def setUp(self):
        transport = patch("baseline.HTTPSConnection")
        self.conn = transport.start().return_value
        self.addCleanup(transport.stop)
        clock = patch("baseline.time.time", return_value=2_000_000_000)
        self.now = clock.start()
        self.addCleanup(clock.stop)
        self.response = self.conn.getresponse.return_value
        self.response.status = 200
        self.day = date(2026, 3, 10)

    def sample(self, day):
        start = int(bounds(day)[0].timestamp() * 1000)
        bars = [{"t": start + i * 30_000, "v": 100.75 + i} for i in range(slots(day))]
        return {"ticker": "SPY", "status": "OK", "adjusted": False, "results": bars}

    def test_normal_and_short_days(self):
        for day, count in [(self.day, 780), (date(2027, 11, 26), 420)]:
            self.response.read.return_value = json.dumps(self.sample(day)).encode()
            volumes = fetch_day(day, "dummy")
            self.assertEqual(volumes, {i: 101 + i for i in range(count)})
            start, end = [int(x.timestamp() * 1000) for x in bounds(day)]
            method, path = self.conn.request.call_args.args
            self.assertEqual(method, "GET")
            self.assertIn(f"/SPY/range/30/second/{start}/{end - 1}?", path)
            self.assertNotIn("dummy", path)
            self.assertEqual(self.conn.request.call_args.kwargs["headers"]["Authorization"],
                             "Bearer dummy")
            self.conn.close.assert_called()

    def test_invalid_input_never_sends_a_request(self):
        self.now.return_value = bounds(self.day)[1].timestamp() - 1
        for day, key in [(self.day, "dummy"), (date(2026, 1, 1), "dummy"),
                         (date(2026, 3, 9), "bad\nkey"), (date(2026, 3, 9), "")]:
            with self.assertRaises(ValueError):
                fetch_day(day, key)
        self.conn.request.assert_not_called()

    def test_rejects_missing_duplicate_and_misaligned_slots(self):
        for action in ("gap", "duplicate", "unaligned"):
            data = self.sample(self.day)
            rows = data["results"]
            if action == "gap":
                rows.pop(150)
            elif action == "duplicate":
                rows[150] = rows[149]
            else:
                rows[150]["t"] += 1000
            self.response.read.return_value = json.dumps(data).encode()
            with self.assertRaises(ValueError):
                fetch_day(self.day, "dummy")

    def test_rejects_uncertain_or_bad_data(self):
        for override in ({"status": "ERROR"}, {"ticker": "QQQ"}, {"adjusted": True},
                         {"next_url": "https://example.invalid"}, {"resultsCount": 1}):
            self.response.read.return_value = json.dumps(self.sample(self.day) | override).encode()
            with self.assertRaises(ValueError):
                fetch_day(self.day, "dummy")
        data = self.sample(self.day)
        for volume in (0, -1, float("inf"), float("nan"), "999", True, None):
            data["results"][0]["v"] = volume
            self.response.read.return_value = json.dumps(data).encode()
            with self.assertRaises(ValueError):
                fetch_day(self.day, "dummy")

    def test_no_redirect_or_response_detail_leak(self):
        self.response.status = 307
        with self.assertRaisesRegex(ValueError, "307"):
            fetch_day(self.day, "dummy")
        self.conn.request.assert_called_once()
        self.response.read.assert_not_called()
        self.response.status = 200
        self.response.read.side_effect = TimeoutError("dummy")
        with self.assertRaises(ValueError) as exc:
            fetch_day(self.day, "dummy")
        self.assertNotIn("dummy", str(exc.exception))
