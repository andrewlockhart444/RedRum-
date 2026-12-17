"""Static checks only. TradingView must compile and run the indicator."""
from datetime import date, timedelta
from pathlib import Path
import re
import unittest

from sessions import bounds

SOURCE = (Path(__file__).resolve().parents[1] / "last_minute.pine").read_text(encoding="utf-8")


def date_set(name):
    body = re.search(rf"{name} = array\.from\(([^)]+)\)", SOURCE).group(1)
    return {date.fromisoformat(item.strip()) for item in body.split(",")}


class PineStaticTests(unittest.TestCase):
    def test_calendar_matches_2026_and_2027_python_worker(self):
        closed = date_set("holidays")
        early = date_set("halfDays")
        self.assertIn('const string CT = "America/Chicago"', SOURCE)
        self.assertIn('array.includes(halfDays, dateKey) ? 12 : 15', SOURCE)
        self.assertIn('yy == 2026 or yy == 2027', SOURCE)
        day = date(2026, 1, 1)
        while day.year < 2028:
            hours = bounds(day)
            if day.weekday() >= 5 or day in closed:
                self.assertIsNone(hours, day)
            else:
                self.assertIsNotNone(hours, day)
                self.assertEqual(hours[1].hour, 12 if day in early else 15, day)
            day += timedelta(days=1)

    def test_paper_indicator_uses_supported_sources_and_one_alert_site(self):
        self.assertTrue(SOURCE.startswith("//@version=6\nindicator("))
        self.assertNotIn("strategy.", SOURCE)
        self.assertIn('feed == "SP:SPX" or feed == "SPREADEX:SPX"', SOURCE)
        self.assertIn("not chart.is_standard", SOURCE)
        self.assertIn("timeframe.multiplier != 1", SOURCE)
        self.assertIn("includeUp = input.bool(false", SOURCE)
        self.assertIn("if newEvent and (firstSide == -1 or includeUp)", SOURCE)
        self.assertEqual(re.findall(r"^\s*alert\((.*)\)$", SOURCE, re.MULTILINE),
                         ["compact ? brief : note, alert.freq_once_per_bar"])

    def test_compact_alert_only_changes_message(self):
        self.assertIn('compact = input.bool(false, "Compact SPXW phone alerts"', SOURCE)
        self.assertIn('firstSide := up ? 1 : -1', SOURCE)
        self.assertIn('string brief = firstSide == 1 ? "🟢 SPXW CALLS" : "🔴 SPXW PUTS"', SOURCE)
        self.assertEqual(len(re.findall(r"\bcompact\b", SOURCE)), 3)
        self.assertIn('alert(compact ? brief : note, alert.freq_once_per_bar)', SOURCE)

    def test_previous_candle_and_live_coverage_guards(self):
        for guard in (
            "time[1] == refStart and time_close[1] == finalStart",
            "high[1] > low[1]", "haveRange and high > hi", "haveRange and low < lo",
            "varip int firstSide = 0", "barstate.isrealtime and not barstate.isconfirmed",
            "timenow < time_close", "const int MAX_GAP_MS = 5000",
            "timenow - refStart > MAX_GAP_MS", "timenow - lastUpdate > MAX_GAP_MS",
            "not mutedToday and inCurrentBar", "if armed and firstSide == 0 and not ambiguous",
        ):
            self.assertIn(guard, SOURCE)
