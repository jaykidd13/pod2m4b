"""Focused tests for the authoritative America/Detroit clock."""
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import clock


class DetroitClockTests(unittest.TestCase):
    def test_utc_instant_converts_to_previous_local_date(self):
        instant = datetime(2026, 1, 1, 2, 30, tzinfo=timezone.utc).timestamp()
        local = clock.from_timestamp(instant)
        self.assertEqual(local.date().isoformat(), "2025-12-31")
        self.assertEqual(local.hour, 21)
        # Android/Termux may use libc's device timezone when Python tzdata is
        # unavailable. Both paths must produce the correct Detroit offset.
        if clock._LOCAL_ZONE is not None:
            self.assertEqual(local.tzinfo.key, "America/Detroit")
        else:
            self.assertEqual(local.strftime("%z"), "-0500")

    def test_dst_spring_transition_uses_local_timezone_rules(self):
        before = clock.from_timestamp(datetime(2026, 3, 8, 6, 30, tzinfo=timezone.utc).timestamp())
        after = clock.from_timestamp(datetime(2026, 3, 8, 7, 30, tzinfo=timezone.utc).timestamp())
        self.assertEqual(before.strftime("%z"), "-0500")
        self.assertEqual(after.strftime("%z"), "-0400")
        self.assertEqual(before.date(), after.date())

    def test_dst_fall_transition_uses_local_timezone_rules(self):
        before = clock.from_timestamp(datetime(2026, 11, 1, 5, 30, tzinfo=timezone.utc).timestamp())
        after = clock.from_timestamp(datetime(2026, 11, 1, 6, 30, tzinfo=timezone.utc).timestamp())
        self.assertEqual(before.strftime("%z"), "-0400")
        self.assertEqual(after.strftime("%z"), "-0500")

    def test_local_date_is_derived_from_local_clock(self):
        zone = clock._LOCAL_ZONE or datetime.now().astimezone().tzinfo
        fixed = datetime(2026, 12, 21, 0, 15, tzinfo=zone)
        with patch.object(clock, "now", return_value=fixed):
            self.assertEqual(clock.local_date().isoformat(), "2026-12-21")

    def test_status_identifies_timezone_and_clock_source(self):
        result = clock.status()
        if clock._LOCAL_ZONE is not None:
            self.assertEqual(result["timezone"], "America/Detroit")
            self.assertIn("device system clock", result["clock_source"])
        else:
            self.assertEqual(result["timezone"], "device-local (expected America/Detroit)")
            self.assertIn("Android device system timezone", result["clock_source"])
        self.assertTrue(result["local_date"])


if __name__ == "__main__":
    unittest.main()
