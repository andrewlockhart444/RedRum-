import unittest
from datetime import date, datetime, timedelta, timezone

from sessions import CT, bounds, is_open, slots


class SessionTests(unittest.TestCase):
    def test_regular_boundaries(self):
        day = date(2027, 1, 4)
        start, end = bounds(day)
        self.assertEqual(start, datetime(2027, 1, 4, 8, 30, tzinfo=CT))
        self.assertEqual(end, datetime(2027, 1, 4, 15, tzinfo=CT))
        self.assertFalse(is_open(start - timedelta(microseconds=1)))
        self.assertTrue(is_open(start))
        self.assertTrue(is_open(end - timedelta(microseconds=1)))
        self.assertFalse(is_open(end))
        self.assertEqual(slots(day), 780)

    def test_dst_transitions_in_utc(self):
        for month, day, hour in [(3, 12, 14), (3, 15, 13), (11, 5, 13), (11, 8, 14)]:
            start = datetime(2027, month, day, hour, 30, tzinfo=timezone.utc)
            with self.subTest(start=start):
                self.assertTrue(is_open(start))
                self.assertFalse(is_open(start - timedelta(seconds=1)))
                self.assertFalse(is_open(start + timedelta(hours=6, minutes=30)))

    def test_half_days(self):
        for day in (date(2026, 11, 27), date(2026, 12, 24), date(2027, 11, 26)):
            with self.subTest(day=day):
                start, end = bounds(day)
                self.assertEqual(end.hour, 12)
                self.assertTrue(is_open(start))
                self.assertTrue(is_open(end - timedelta(seconds=30)))
                self.assertFalse(is_open(end))
                self.assertEqual(slots(day), 420)

    def test_weekends_holidays_and_unknown_years(self):
        for day in (date(2025, 12, 30), date(2026, 7, 3), date(2026, 11, 26),
                    date(2027, 1, 2), date(2027, 3, 26), date(2027, 6, 18),
                    date(2027, 7, 5), date(2027, 12, 24), date(2028, 1, 3)):
            with self.subTest(day=day):
                self.assertIsNone(bounds(day))
                self.assertEqual(slots(day), 0)
                self.assertFalse(is_open(datetime(day.year, day.month, day.day, 10, tzinfo=CT)))
        self.assertFalse(is_open(datetime(2027, 1, 4, 10)))

    def test_special_dates_with_full_hours(self):
        for day in (date(2026, 7, 2), date(2027, 7, 2), date(2027, 12, 23), date(2027, 12, 31)):
            self.assertEqual(slots(day), 780)

    def test_calendar_totals(self):
        for year, shortened in [(2026, 2), (2027, 1)]:
            totals = [slots(date(year, 1, 1) + timedelta(days=i)) for i in range(365)]
            self.assertEqual(totals.count(420), shortened)
            self.assertEqual(totals.count(780), 251 - shortened)
