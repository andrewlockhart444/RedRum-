"""Tick-order and integration tests. All prices are invented."""
from contextlib import closing
from datetime import date, datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch

from chain import symbol
from closing import ClosingStudy, adjacent, fresh_quote, idle, simulated
from closing_log import Ticker
from journal import Journal
from massive_feed import MassiveFeed
from sessions import CT
from worker import save_closing

DAY = date(2027, 1, 6)
PUT = symbol(DAY, 'P', 6975)
CHAIN = {'P':[6970,6975,6980,6985], 'C':[6975,6980,6985,6990]}


def prep(day=DAY, levels=()):
    study = ClosingStudy(day, levels=levels)
    study.chain = CHAIN
    for i in range(-4, 60):
        x = 6980 if i == 59 else 6984 if i == 0 else 6982
        stamp = study.start+i
        study.on_tick(stamp, x, stamp+.05, {})
    return study


def sample(study, second, price, *, quotes=None, delay=.02):
    t = study.trigger+second
    q = quotes or {}
    study.on_tick(t,price,t+delay,q)
    return study.frame(t+delay,q)


class ClosingTests(unittest.TestCase):
    def test_strict_range_boundary_and_no_change_after_freeze(self):
        s = prep()
        self.assertEqual(s.frame(s.start+59,{})['phase'],'BUILDING')
        for sec,price in enumerate([6980,6984,6982]):
            self.assertEqual(sample(s,sec,price)['phase'],'ARMED')
        out = sample(s,3,6979.85)
        self.assertEqual((out['low'],out['high'],out['phase']),(6980,6984,'PUT'))
        self.assertEqual((out['strike'],out['itm']),(6975,6980))
        self.assertIsNone(out['target'])
        self.assertEqual(sample(s,4,6970)['strike'],6975)
        self.assertEqual(s.frame(s.close,{})['phase'],'ENDED')

    def test_exact_strike_and_irregular_listings(self):
        self.assertEqual(adjacent([6970,6975,6980],6975,'C'),(6980,6970))
        self.assertEqual(adjacent([6975,6978.5,6980],6979.85,'P'),(6978.5,6980))
        self.assertEqual(adjacent([],6979.85,'P'),(None,None))
        s=prep()
        s.chain={}
        r=sample(s,0,6979.85,quotes={PUT:(s.trigger-.2,.90,.95)})
        self.assertIsNone(r['strike'])
        self.assertIsNone(r['entry_ask'])

    def test_reentry_consumes_same_side_and_opposite(self):
        s = prep(levels=[6975,6985,6990])
        out = sample(s,0,6984.50)
        self.assertEqual((out['phase'],out['strike'],out['itm']),('CALL',6985,6980))
        self.assertEqual(sample(s,.1,6984)['phase'],'REENTRY')
        self.assertEqual(sample(s,.2,6998)['phase'],'REENTRY')
        r=sample(s,.3,6978)
        self.assertEqual((r['phase'],r['side'],r['target_hit']),('WHIPSAW','C',False))
        self.assertEqual(r['break_at'],out['break_at'])

    def test_manual_level_and_same_contract(self):
        s=prep(levels=[6975,6977,6985])
        r=sample(s,0,6979.85,quotes={PUT:(s.trigger-1,.90,1)})
        self.assertEqual(r['entry_ask'],1)
        self.assertEqual(r['target'],6977)
        r=sample(s,1,6976.99,quotes={PUT:(s.trigger,.95,1.05)})
        self.assertTrue(r['target_hit'])
        self.assertEqual(r['option']['symbol'],PUT)
        self.assertEqual(r['points'],-2.86)

    def test_future_stale_locked_or_wide_no_paper_entry(self):
        for offset,b,a in [(1,.99,1),(-2.01,.99,1),(-1,1,1),(-1,3,1),(-1,.20,1)]:
            s=prep()
            r=sample(s,0,6979,quotes={PUT:(s.trigger+offset,b,a)})
            self.assertIsNone(r['entry_ask'])
            later=sample(s,1,6978,quotes={PUT:(s.trigger+.5,.99,1)})
            self.assertIsNone(later['entry_ask'])
            self.assertIsNotNone(later['option'])
        self.assertIsNone(fresh_quote({},None,0))

    def test_partial_or_gapped_range_is_suppressed(self):
        s=ClosingStudy(DAY)
        sample(s,-59,6983)
        self.assertEqual(sample(s,0,6980)['phase'],'BLOCKED')
        s=prep()
        self.assertEqual(sample(s,5,6979)['phase'],'BLOCKED')
        self.assertIsNone(s.side)
        s=prep()
        s.interrupt(s.trigger)
        self.assertEqual(sample(s,0,6978)['phase'],'BLOCKED')

    def test_invalid_time_order_and_age(self):
        for lag in (-.1,3.01):
            s=prep()
            self.assertEqual(sample(s,0,6979,delay=lag)['phase'],'BLOCKED')
        s=prep()
        sample(s,0,6981)
        self.assertEqual(sample(s,0,6982)['phase'],'BLOCKED')
        s=prep()
        sample(s,0,6979)
        stale=s.frame(s.trigger+5.1,{})
        self.assertIsNone(stale["price"])
        self.assertEqual(stale['phase'],'BLOCKED')

    def test_holidays_half_days_and_dst(self):
        with self.assertRaises(ValueError):
            ClosingStudy(date(2027,11,25))
        for day,hour,offset in [(date(2027,11,26),11,-6),(date(2027,6,1),14,-5),(DAY,14,-6)]:
            s=prep(day)
            t=datetime.fromtimestamp(s.trigger,CT)
            self.assertEqual((t.hour,t.minute,t.utcoffset().total_seconds()),(hour,59,offset*3600))
            self.assertEqual(sample(s,0,6984.01)['phase'],'CALL')
        self.assertIsNone(idle(datetime(2026,12,25,10,tzinfo=CT))['close'])
        self.assertEqual(idle(datetime(2026,12,16,22,tzinfo=CT))['phase'],'CLOSED')

    def test_tick_at_close_never_triggers(self):
        s=prep()
        for i in range(60):
            sample(s,i,6981)
        r=sample(s,60,6979)
        self.assertIsNone(r['side'])
        self.assertEqual(r['phase'],'ENDED')

    def test_synthetic_cases_and_html(self):
        d=simulated()
        self.assertEqual([c['frames'][91]['phase'] for c in d['scenarios']],
                         ['PUT','CALL','WHIPSAW','ARMED'])
        with TemporaryDirectory() as folder:
            path=Path(folder)/'closing.html'
            save_closing(d, path)
            embedded=path.read_text().split('id="payload">')[1].split('</script>')[0]
            self.assertEqual(json.loads(embedded),d)

    def test_stream_persists_events_between_30s_scans(self):
        with closing(Journal()) as db:
            ticker=Ticker(db)
            s=prep()
            f=MassiveFeed('offline',study=s,ticker_only=True,on_frame=ticker.record)
            self.assertEqual(f.markets,('indices','options'))
            f._quotes[PUT]=(s.trigger-.2, .95,1)
            for i,x in [(0,6981),(.2,6979.85),(.6,6981),(.8,6986)]:
                f._ingest('indices',dict(ev='V',T='I:SPX',val=x,t=round((s.trigger+i)*1000)),
                          s.trigger+i+.02)
            frames=ticker.archive(DAY)['scenarios'][0]['frames']
            self.assertEqual([r['phase'] for r in frames],['ARMED','PUT','REENTRY','WHIPSAW'])
            self.assertEqual(frames[1]['entry_ask'],1)
            self.assertEqual(len(frames[0]['trail']),1)
            self.assertEqual(db.report()['paper_signals'],0)
            self.assertEqual(ticker.archive(DAY)['mode'],'Recorded replay')
            with self.assertRaises(ValueError):
                ticker.archive(date(2027,1,5))

    def test_summary_counts_only_completed_and_distinguishes_both_sides(self):
        with closing(Journal()) as db:
            log = Ticker(db)
            simulated_days = [date(2027,1,i) for i in (4,5,6,7,8)]
            for idx, day in enumerate(simulated_days):
                study = prep(day)
                for sec in range(60 if idx != 4 else 20):
                    price = [6979,6985,6981,6979 if sec<5 else 6990,6978][idx]
                    sample(study, sec, price)
                log.record(study.frame(study.close, {}, history=False))
            stats = log.summary()
            self.assertEqual(stats["sessions"],5)
            self.assertEqual(stats["incomplete"],1)
            self.assertEqual(stats["calls"],1)
            self.assertEqual(stats["puts"],2)
            self.assertEqual(stats["no_break"],1)
            self.assertEqual(stats["both_sides"],1)
            self.assertEqual(stats["break_with_quote"],0)

    def test_four_event_times_fully_replayed(self):
        with closing(Journal()) as db:
            log = Ticker(db)
            study = prep()
            for i in range(4):
                log.record(sample(study,i,6980))
            r = log.archive(DAY)["scenarios"][0]["frames"][-1]
            self.assertEqual(len(r["trail"]),4)
            self.assertEqual(r["trail"][-1][0],r["event_at"])

    def test_index_only_mode(self):
        f=MassiveFeed('example',study=prep(),index_only=True,ticker_only=True)
        self.assertEqual(f.markets,('indices',))

    def test_close_only_is_not_a_replay(self):
        with closing(Journal()) as db:
            t=Ticker(db)
            s=ClosingStudy(DAY)
            t.record(s.frame(s.close,{},history=False))
            with self.assertRaises(ValueError):
                t.archive(DAY)


class ChainStreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_rolled_options_retain_first_symbol(self):
        s=prep()
        sample(s,0,6979.85)
        s.chain={side:list(range(6700,7250,5)) for side in ('P','C')}
        f=MassiveFeed('dummy',study=s,ticker_only=True)
        f._indices['I:SPX']=(s.trigger,7120)
        await f._roll(AsyncMock(),datetime.fromtimestamp(s.trigger+1, CT))
        self.assertIn(PUT,f._contracts)
        self.assertIn(symbol(DAY,'C',7125),f._contracts)

    async def test_late_listings_not_used(self):
        s=ClosingStudy(DAY)
        f=MassiveFeed('dummy',study=s,ticker_only=True)
        with patch("massive_feed.time.time", return_value=s.trigger), patch("massive_feed.fetch_chain") as lookup:
            await f._listings()
            lookup.assert_not_called()
            self.assertFalse(s.chain)
