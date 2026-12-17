import json
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

from trader_consensus import load_consensus


NOW = datetime(2027, 2, 1, 15, tzinfo=UTC)


def stamp(seconds):
    return (NOW + timedelta(seconds=seconds)).isoformat()


def sample(count=3):
    traders, calls = [], []
    for i in range(count):
        traders.append({
            "trader": f"t{i}", "source_group": f"g{i}",
            "record_url": f"https://example.invalid/evidence/{i}",
            "history_start": "2026-07-31T00:00:00Z",
            "history_end": "2027-01-31T00:00:00Z",
            "net_expectancy": 1.1, "max_drawdown_pct": 27,
            "reviewed_at": stamp(-600),
        })
        calls.append({
            "trader": f"t{i}", "url": f"https://example.invalid/posts/{i}",
            "published_at": stamp(-30), "observed_at": stamp(-5),
            "direction": "bearish",
        })
    return {"traders": traders, "calls": calls}


class ConsensusTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "traders.json"

    def run_vote(self, doc, now=NOW):
        self.path.write_text(json.dumps(doc), encoding="utf-8")
        return load_consensus(self.path, now)

    def test_only_aggregate_data_returned(self):
        self.assertEqual(self.run_vote(sample()), {
            "independent_groups": 3, "bearish": 3, "bullish": 0, "neutral": 0,
            "conflicted": 0, "confirmed": True, "status": "evaluated",
        })

    def test_minimum_and_fraction(self):
        self.assertFalse(self.run_vote(sample(2))["confirmed"])
        for n in (4, 5):
            doc = sample(n)
            doc["calls"][0]["direction"] = "neutral"
            self.assertEqual(self.run_vote(doc)["confirmed"], n == 5)
            doc["calls"][0]["direction"] = "bullish"
            self.assertFalse(self.run_vote(doc)["confirmed"])

    def test_call_cannot_verify_itself(self):
        doc = sample()
        doc["traders"] = []
        for c in doc["calls"]:
            c.update(source_group=c["trader"], verified_record=True)
        self.assertEqual(self.run_vote(doc)["independent_groups"], 0)

    def test_ineligible_review(self):
        for key, value in (
            ("net_expectancy", -1), ("net_expectancy", 0),
            ("net_expectancy", True), ("net_expectancy", float("nan")),
            ("max_drawdown_pct", -3), ("max_drawdown_pct", 105),
            ("history_end", "2027-01-30T23:59:59Z"),
            ("reviewed_at", stamp(1)), ("reviewed_at", stamp(-20)),
            ("reviewed_at", "2026-06-01T12:00:00Z"),
            ("reviewed_at", "2027-01-31T12:00:00"),
            ("record_url", "http://example.invalid/not-secure"),
            ("record_url", "https://user@example.invalid/private"),
        ):
            with self.subTest(key=key, value=value):
                doc = sample()
                doc["traders"][0][key] = value
                self.assertFalse(self.run_vote(doc)["confirmed"])
        doc = sample()
        del doc["traders"][0]["max_drawdown_pct"]
        self.assertEqual(self.run_vote(doc)["status"], "invalid")

    def test_temporal_boundaries(self):
        for age, expected in ((300, True), (301, False)):
            doc = sample()
            doc["calls"][0]["published_at"] = stamp(-age)
            self.assertEqual(self.run_vote(doc)["confirmed"], expected)
        for key, value in (("observed_at", stamp(1)), ("published_at", stamp(1)),
                           ("observed_at", stamp(-60)), ("published_at", "bad")):
            doc = sample()
            doc["calls"][0][key] = value
            self.assertFalse(self.run_vote(doc)["confirmed"])

    def test_dedup_groups_and_permalinks(self):
        doc = sample()
        doc["calls"].append(dict(doc["calls"][0]))
        doc["traders"][1]["source_group"] = "G0"
        self.assertEqual(self.run_vote(doc)["bearish"], 2)
        for group, field in (("traders", "record_url"), ("calls", "url")):
            doc = sample()
            doc[group][0][field] = doc[group][1][field] + "/?ref=copy"
            self.assertEqual(self.run_vote(doc)["status"], "invalid")

    def test_conflict_blocks_four_of_five(self):
        doc = sample(6)
        doc["traders"][0]["source_group"] = "g1"
        doc["calls"][0]["direction"] = "bullish"
        result = self.run_vote(doc)
        self.assertEqual((result["bearish"], result["conflicted"]), (4, 1))
        self.assertFalse(result["confirmed"])

    def test_newer_call_and_ties(self):
        doc = sample()
        other = dict(doc["calls"][1], direction="bullish", url="https://example.invalid/update")
        doc["calls"].insert(0, other)
        self.assertEqual(self.run_vote(doc)["conflicted"], 1)
        other["published_at"] = stamp(-60)
        self.assertTrue(self.run_vote(doc)["confirmed"])
        other["published_at"] = stamp(-10)
        self.assertEqual(self.run_vote(doc)["bullish"], 1)
        other["observed_at"] = stamp(1)
        self.assertTrue(self.run_vote(doc)["confirmed"])

    def test_no_sticky_votes_after_errors(self):
        self.assertEqual(load_consensus(None, NOW)["status"], "unconfigured")
        self.assertEqual(load_consensus(self.path, NOW)["status"], "invalid")
        self.assertTrue(self.run_vote(sample())["confirmed"])
        self.assertFalse(load_consensus(self.path, NOW.replace(tzinfo=None))["confirmed"])
        for data in (b"{", b"null", b"[]", b"\xff", b'{"traders":[],"traders":[],"calls":[]}'):
            self.path.write_bytes(data)
            self.assertEqual(load_consensus(self.path, NOW)["status"], "invalid")
