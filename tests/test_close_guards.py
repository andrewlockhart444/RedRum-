"""Regression cases for collisions between receipt time and market time."""
import asyncio
from contextlib import closing
from copy import copy
from datetime import datetime
from itertools import product
import unittest
from unittest.mock import patch, Mock, AsyncMock

from closing import ClosingStudy, ct, fresh_quote
from closing_log import Ticker
from journal import Journal
from sessions import CT
from test_closing import DAY, PUT, prep, sample
from worker import Observer, run


class BoundaryTests(unittest.TestCase):
    def test_first_break_against_every_five_price_path(self):
        # Below, lower boundary, inside, upper boundary, above. Use a
        # batch calculation as an independent check on tick-by-tick state.
        base = prep()
        for sec in range(55):
            sample(base,sec,6982)
        for prices in product((6979,6980,6982,6984,6985),repeat=5):
            s = copy(base)
            s.trail = base.trail.copy()
            for sec,price in enumerate(prices,55):
                stamp = s.trigger + sec
                s.on_tick(stamp,price,stamp+.02,{})
            hits = [(i,p) for i,p in enumerate(prices) if p < 6980 or p > 6984]
            if not hits:
                expected = ('NO_BREAK',None,None)
            else:
                i,p = hits[0]
                crossed = min(prices) < 6980 and max(prices) > 6984
                back = any(6980 <= v <= 6984 for v in prices[i+1:])
                end = 'WHIPSAW' if crossed else 'REENTRY' if back else 'PUT' if p < 6980 else 'CALL'
                expected = (end,p,s.trigger+55+i)
            self.assertEqual((s._outcome(),s.break_price,s.break_at),expected,prices)

    def test_arm_only_after_ordered_final_minute_event(self):
        s = prep()
        self.assertEqual(s.frame(s.trigger + .1, {})['phase'], "SYNC")
        before = sample(s, -.1, 6979.3, delay=.4)
        self.assertEqual((before["low"], before["phase"], before["valid"]), (6979.3, "SYNC", False))
        opening = sample(s, 0, 6979.85, delay=.5)
        self.assertEqual((opening["low"], opening["phase"]), (6979.3, "ARMED"))
        # A late previous-minute message after the trigger may not change the range.
        result = sample(s, -.01, 6970, delay=.9)
        self.assertFalse(result['valid'])
        self.assertEqual((result['low'],result['phase']), (6979.3,'BLOCKED'))

    def test_late_receipt_does_not_get_a_stale_ask(self):
        s = prep()
        row = sample(s, 0, 6979.85, quotes={PUT: (s.trigger-1.9,.9,1)}, delay=2.9)
        self.assertEqual(row['phase'], "PUT")
        self.assertIsNone(row['entry_ask'])
        self.assertIsNone(row['entry_bid'])
        self.assertIsNone(row['option'])
        self.assertEqual(row['break_received'], ct(s.trigger+2.9))
        self.assertIsNotNone(row['quote_issue'])

    def test_quote_must_pass_both_clocks(self):
        s = prep()
        t = s.trigger
        for q in [(t+.1,.90,1), (t-1.51,.9,1), (t, .8, .8), ('bad',.90,1), (), None]:
            self.assertIsNone(fresh_quote({PUT:q}, PUT, t, received=t+.5))
        row = sample(s,0,6979.85,quotes={PUT:(t-1.5,.9,1)}, delay=.5)
        self.assertEqual((row['entry_age'],row['entry_bid'],row['entry_ask']), (2., .9, 1))

    def test_late_preclose_tick_is_incomplete_never_no_break(self):
        s = prep()
        for second in range(60):
            sample(s, second, 6981)
        self.assertEqual(s.frame(s.close,{})['outcome'], 'NO_BREAK')
        last = sample(s, 59.5, 6979, delay=.51)
        self.assertEqual(last['outcome'], 'INCOMPLETE')
        self.assertIsNone(last['side'])
        self.assertFalse(last['valid'])
        self.assertIn('cutoff',last['issue'])
        with closing(Journal()) as db:
            ticker = Ticker(db)
            ticker.record(last)
            stats = ticker.summary()
            self.assertEqual((stats['no_break'], stats['incomplete'], stats['puts']), (0,1,0))

    def test_exact_cutoff_ignored_and_teardown_keeps_evidence(self):
        s = prep()
        for second in range(60):
            sample(s, second, 6981)
        sample(s,60,6999)
        s.interrupt(s.close+.1)
        self.assertEqual(s.frame(s.close,{})['outcome'],'NO_BREAK')

    def test_frame_and_stats_agree_when_feed_goes_silent(self):
        s = prep()
        sample(s, 0, 6979)
        ended = s.frame(s.close,{})
        self.assertFalse(ended['valid'])
        self.assertEqual(ended['outcome'],'INCOMPLETE')
        self.assertIsNotNone(ended['issue'])
        # Upper bound is strict, even when rounded display age reads 5.000.
        s.last = s.close - 5.0001
        self.assertEqual(s.frame(s.close,{})['outcome'],'INCOMPLETE')

    def test_first_break_does_not_flip(self):
        s = prep()
        for i in range(60):
            sample(s,i,6978 if i < 3 else 6981 if i < 9 else 6992)
        row = s.frame(s.close,{})
        self.assertEqual((row["outcome"],row["side"],row["break_price"]),('WHIPSAW','P',6978))
        self.assertTrue(row['reentered'])

    def test_archive_uses_actual_event_time_and_avoids_identical_trail_points(self):
        s=prep()
        with closing(Journal()) as db:
            ticker=Ticker(db)
            ticker.record(dict(s.frame(s.start+59.1,{}),at=ct(s.start+.1),event_at=ct(s.start-.01)))
            for i in range(2):
                ticker.record(sample(s,0,6981))
            frames=ticker.archive(DAY)['scenarios'][0]['frames']
            self.assertEqual(len(frames),2)
            self.assertEqual(len(frames[-1]['trail']),2)


class LoopTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancel_stream_on_storage_failure(self):
        now = datetime(2027,1,6,14,56,tzinfo=CT)
        feed = Mock()
        stopped = asyncio.Event()

        async def connected():
            try:
                await asyncio.Future()
            finally:
                stopped.set()

        feed.run = connected
        ticker = Mock()
        ticker.update.side_effect = [None, OSError("write failed"), OSError("write failed")]
        with closing(Journal()) as db, patch("massive_feed.MassiveFeed", return_value=feed), \
             patch("worker.datetime") as clock:
            clock.now.return_value = now
            with self.assertRaisesRegex(OSError, 'write failed'):
                await run(Observer(db), "dummy", ticker, ticker_only=True)
            self.assertTrue(stopped.is_set())

    async def test_close_drain_cannot_create_signals(self):
        s = prep()
        for i in range(60):
            sample(s,i,6981)
        feed = Mock()
        feed.run = AsyncMock()
        values = [s.close-.2,s.close,s.close+3.2,s.close+10]
        calls = []

        async def wait(interval):
            calls.append(interval)
            if len(calls) == 1:
                sample(s,59.75,6979,delay=.35)
            else:
                raise asyncio.CancelledError

        with closing(Journal()) as db, patch("massive_feed.MassiveFeed", return_value=feed), \
             patch("worker.ClosingStudy",return_value=s), patch("worker.datetime") as clock, \
             patch("worker.asyncio.sleep",side_effect=wait):
            clock.now.side_effect = [datetime.fromtimestamp(v,CT) for v in values]
            ticker = Ticker(db)
            with self.assertRaises(asyncio.CancelledError):
                await run(Observer(db), "dummy", ticker, ticker_only=True)
            self.assertEqual(calls[0],3)
            self.assertEqual((ticker.summary()['incomplete'],ticker.summary()['puts']),(1,0))
