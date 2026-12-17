"""Synthetic market data only. No network, accounts or credentials."""
import asyncio
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from massive_feed import EQUITIES, MassiveFeed, _puts


NOW = datetime(2027, 1, 4, 17, tzinfo=timezone.utc)
END = int(NOW.timestamp())
SYMBOL = "O:SPXW270104P07000000"


def quote(symbol, price, stamp):
    return dict(ev="Q", sym=symbol, bp=price, ap=price + 0.1, bs=5,
                t=1000 * stamp, q=stamp, **{"as": 5})


def trade(symbol, price, stamp, **kwargs):
    return dict(ev="T", sym=symbol, p=price, s=10, t=1000 * stamp, q=stamp, **kwargs)


class FeedTests(unittest.TestCase):
    def setUp(self):
        self.feed = f = MassiveFeed("dummy")
        f._ready = dict.fromkeys(["indices", "stocks", "options"], END - 31)
        f._contracts = _puts(7000, NOW)
        for s, val in (("I:SPX", 7000), ("I:VIX", 19)):
            f._ingest("indices", dict(ev="V", T=s, val=val, t=1000 * (END - 10)), END)
        for t in range(END - 30, END + 1, 5):
            for s in EQUITIES:
                f._ingest("stocks", quote(s, 101 if t == END - 30 else 100, t), t)
            f._ingest("stocks", trade("SPY", 100 if t != END else 100.1, t), t)
            f._ingest("options", quote(SYMBOL, 6, t), t)
            f._ingest("options", trade(SYMBOL, 6, t, c=[209]), t)

    def test_rolling_volume_and_sequence_deduplication(self):
        self.feed._ingest("stocks", trade("SPY", 100, END), END)
        self.feed._ingest("options", trade(SYMBOL, 6, END + 1, c=[201]), END + 1)
        row = self.feed.snapshot(NOW)
        self.assertEqual(row["volume"], 60)
        self.assertEqual(row["sell_volume"], 50)
        self.assertEqual(row["max_age"], 10)
        self.assertEqual(row["weak_sectors"], 11)
        self.assertEqual(row["option"], dict(symbol=SYMBOL, bid=6, ask=6.1, volume=60))
        self.assertEqual(row["spx"], 7000)
        self.assertTrue(row["realtime"])

    def test_gap_in_spy_invalidates_window(self):
        self.feed._ingest("stocks", trade("SPY", 100, END + 6), END + 6)
        for s in EQUITIES:
            self.feed._ingest("stocks", quote(s, 100, END + 6), END + 6)
        with self.assertRaisesRegex(ValueError, "continuous SPY"):
            self.feed.snapshot(NOW + timedelta(seconds=6))

    def test_side_requires_recent_bid(self):
        self.feed._ingest("stocks", trade("SPY", 100, END + 2), END + 2)
        self.assertEqual(self.feed.snapshot(NOW + timedelta(seconds=2))["sell_volume"], 50)

    def test_reject_delayed_future_and_stale(self):
        for t in (END - 900, END + 1):
            with self.assertRaises(ValueError):
                self.feed._ingest("stocks", quote("SPY", 90, t), END)
        with self.assertRaisesRegex(ValueError, "stale"):
            self.feed.snapshot(NOW + timedelta(seconds=21))

    def test_missing_sector(self):
        self.feed._forget("XLB")
        with self.assertRaisesRegex(ValueError, "XLB"):
            self.feed.snapshot(NOW)

    def test_one_sided_market_withdraws_old_bid(self):
        event = quote(SYMBOL, 8, END + 1)
        del event["bp"]
        self.feed._ingest("options", event, END + 1)
        with self.assertRaisesRegex(ValueError, "SPXW"):
            self.feed.snapshot(NOW + timedelta(seconds=1))

    def test_option_disconnect_and_restart(self):
        self.feed._reset("options")
        self.assertNotIn(SYMBOL, self.feed._prints)
        self.feed._ready["options"] = END
        with self.assertRaisesRegex(ValueError, "warming up options"):
            self.feed.snapshot(NOW)


class ConnectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_rolling_subscriptions(self):
        f, ws = MassiveFeed("dummy"), AsyncMock()
        f._indices["I:SPX"] = (END, 7000)
        await f._roll(ws, NOW)
        self.assertIn(SYMBOL, f._contracts)
        self.assertIn("Q." + SYMBOL, json.loads(ws.send.call_args.args[0])["params"])
        self.assertIn("T." + SYMBOL, json.loads(ws.send.call_args.args[0])["params"])
        f._indices["I:SPX"] = (END, 7025)
        await f._roll(ws, NOW)
        self.assertNotIn(SYMBOL, f._contracts)
        self.assertEqual(len(f._contracts), 9)
        actions = [json.loads(c.args[0])["action"] for c in ws.send.call_args_list]
        self.assertEqual(actions, ["subscribe", "unsubscribe", "subscribe"])

    async def test_backoff_and_sanitized_error_after_disconnect(self):
        f, ws = MassiveFeed("dummy"), AsyncMock()
        ws.recv.side_effect = ['[{"ev":"status","status":"connected"}]',
                               '[{"ev":"status","status":"auth_success"}]',
                               ConnectionError("dummy")]
        cm = MagicMock()
        cm.__aenter__.return_value = ws
        with patch("massive_feed.connect", return_value=cm), \
                patch("massive_feed.asyncio.sleep", side_effect=asyncio.CancelledError) as wait:
            with self.assertRaises(asyncio.CancelledError):
                await f._maintain("stocks")
            wait.assert_awaited_once_with(1)
        self.assertNotIn("stocks", f._ready)
        with self.assertRaisesRegex(ValueError, "stocks reconnecting") as exc:
            f.snapshot(NOW)
        self.assertNotIn("dummy", str(exc.exception))
        self.assertEqual(ws.send.await_count, 2)
