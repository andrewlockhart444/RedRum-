"""Synthetic market data only. No network, accounts or credentials."""
import asyncio
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

from massive_feed import EQUITIES, MassiveFeed, _puts
from closing import ClosingStudy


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


    def test_spy_print_never_uses_newer_quote(self):
        # The newer bid arrived before a trade that happened a second earlier.
        self.feed._ingest("stocks", quote("SPY", 101, END+2), END+2)
        self.feed._ingest("stocks", trade("SPY", 100, END+1), END+2)
        self.assertEqual(self.feed._prints["SPY"][-1][-1],10)
        self.feed._ingest("stocks", quote("SPY", 102, END+4), END+4)
        self.feed._ingest("stocks", trade("SPY", 101.5, END+3), END+4)
        self.assertEqual(self.feed._prints["SPY"][-1][-1],0)

    def test_regressing_quote_cannot_revive_price(self):
        f = self.feed
        for i,stamp in enumerate([END+3, END+1, END+2], 1):
            event = dict(quote(SYMBOL, 5, stamp), q=END+i)
            f._ingest("options",event,END+4)
        self.assertNotIn(SYMBOL, f._quotes)
        self.assertIsNone(f._quote_at(SYMBOL,END))
        self.assertFalse(f._quote_history.get(SYMBOL))

    def test_invalid_option_conditions_do_not_inflate_volume(self):
        f = self.feed
        f._ingest("options", trade(SYMBOL,6,END+1,c=[209,205]), END+1)
        f._ingest("options", trade(SYMBOL,6,END+2,c=[999]), END+2)
        f._ingest("options", trade(SYMBOL,6,END+3,c=[211]), END+3)
        self.assertEqual(f._prints[SYMBOL][-1][0],END)
        for i, bad in enumerate(["201", [True], [201.0], None], 4):
            with self.assertRaises(ValueError):
                f._ingest("options", trade(SYMBOL,6,END+i,c=bad), END+i)

    def test_bid_ask_withdrawn_at_breadth_reference(self):
        f = self.feed
        f._ingest("stocks", dict(quote("XLB", 101, END+1), bs=0), END+1)
        f._ingest("stocks", quote("XLB",100,END+2), END+2)
        self.assertEqual(f._midpoints["XLB"][-2],(END+1,None))
        self.assertIsNotNone(f._midpoints["XLB"][-3][1])

    def test_option_reset_forgets_quote_history(self):
        f=self.feed
        f._reset("options")
        self.assertNotIn(SYMBOL,f._quote_history)
        self.assertNotIn(SYMBOL,f._quote_frontier)
        self.assertIsNone(f._quote_at(SYMBOL,END))


class CrossingQuoteTests(unittest.TestCase):
    def setUp(self):
        self.study = study = ClosingStudy(NOW.date())
        study.chain = {"P":[7000, 7005], "C":[7000,7005]}
        self.frames = []
        self.feed = MassiveFeed("dummy",study=study,ticker_only=True,on_frame=self.frames.append)
        self.feed._contracts = {SYMBOL}
        self.start = int(study.trigger)
        for sec in range(-61,0):
            self.index(sec*1000,7002 if sec%2 else 7004)

    def index(self, delta, price=7001, lag=.01):
        ms = self.start*1000+delta
        self.feed._ingest("indices", dict(ev="V",T="I:SPX",val=price,t=ms), ms/1000+lag)

    def option(self, offset, price=1.9, size=1):
        ms = self.start*1000 + offset
        message = dict(quote(SYMBOL,price,self.start), t=ms, q=ms, bs=size)
        self.feed._ingest("options",message,ms/1000+.001)

    def test_break_uses_only_observed_quote_at_or_before_event_time(self):
        self.option(-100)
        self.option(50, 1.4)
        self.index(0, lag=.1)
        self.assertEqual(self.frames[-1]["phase"],"PUT")
        self.assertEqual(self.frames[-1]["entry_ask"],2)
        self.assertEqual(self.frames[-1]["option"]["ask"],1.5)

    def test_newer_quote_alone_never_backfills(self):
        self.option(50)
        self.index(0, lag=.1)
        self.assertIsNone(self.frames[-1]["entry_ask"])

    def test_withdrawal_clears_even_an_earlier_ask(self):
        self.option(-100)
        self.option(10,size=0)
        self.option(50,1.4)
        self.index(0,lag=.1)
        self.assertIsNone(self.frames[-1]["entry_ask"])
        self.assertEqual(self.frames[-1]["option"]["ask"],1.5)

    def test_close_boundary_no_late_frame(self):
        n=len(self.frames)
        self.index(59999,lag=.1)
        self.assertEqual(len(self.frames),n)

    def test_disconnect_during_audit_cannot_count_as_no_break(self):
        for sec in range(60):
            self.index(sec*1000,7003)
        with patch("massive_feed.time.time",return_value=self.study.close+.8):
            self.feed._reset('indices')
        self.assertEqual(self.study.frame(self.study.close,{})['outcome'],'INCOMPLETE')

    def test_teardown_after_audit_preserves_evidence(self):
        for sec in range(60):
            self.index(sec*1000,7003)
        with patch("massive_feed.time.time",return_value=self.study.close+3):
            self.feed._reset('indices')
        self.assertEqual(self.study.frame(self.study.close,{})['outcome'],'NO_BREAK')


class ConnectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_standalone_subscribes_only_to_quotes(self):
        study=ClosingStudy(NOW.date())
        study.chain={"P":[7000],"C":[7005]}
        now=datetime.fromtimestamp(study.trigger,timezone.utc)
        f, ws=MassiveFeed("dummy",ticker_only=True,study=study), AsyncMock()
        f._indices["I:SPX"]=(study.trigger,7000)
        await f._roll(ws,now)
        topics=json.loads(ws.send.call_args.args[0])["params"].split(",")
        self.assertEqual(len(topics),2)
        self.assertIn("Q."+SYMBOL,topics)
        self.assertTrue(all(t.startswith("Q.") for t in topics))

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
