from datetime import datetime
from zoneinfo import ZoneInfo

from django.test import SimpleTestCase

from .sla import Calendar


class ServiceCalendarTests(SimpleTestCase):
    def setUp(self):
        self.zone = ZoneInfo("Asia/Shanghai")

    def clock(self, day, hour, minute=0):
        return datetime(2026, 1, day, hour, minute, tzinfo=self.zone)

    def service(self, start, end):
        return Calendar({"timezone": self.zone.key, "weekly": {str(day): [[start, end]] for day in range(7)}})

    def test_a_crosses_midnight_without_counting_closed_hours(self):
        cal = self.service(420, 1350)
        self.assertEqual(cal.add(self.clock(15, 22), 3600), self.clock(16, 7, 30))

    def test_b_counts_through_the_end_of_the_day(self):
        cal = self.service(420, 1440)
        self.assertEqual(cal.add(self.clock(15, 23, 45), 900), self.clock(16, 0))
        self.assertEqual(cal.add(self.clock(15, 23, 45), 1800), self.clock(16, 7, 15))

    def test_default_starts_next_morning_and_operates_on_weekends(self):
        cal = self.service(540, 1080)
        self.assertEqual(cal.add(self.clock(16, 21), 3600), self.clock(17, 10))
        self.assertEqual(cal.between(self.clock(16, 17, 30), self.clock(17, 9, 15)), 2700)

    def test_pause_spanning_closed_hours_extends_only_by_service_time(self):
        cal = self.service(420, 1350)
        pause = cal.between(self.clock(15, 22), self.clock(16, 7, 15))
        self.assertEqual(pause, 2700)
        self.assertEqual(cal.add(self.clock(15, 21), 7200 + pause), self.clock(16, 8, 15))
