from __future__ import annotations

import unittest

from frontdesk.dates import Clock, resolve_date, resolve_time, spoken_time

NOW = Clock.fixed("2026-12-13T10:00:00+05:30")


class DateTests(unittest.TestCase):
    def test_kal_is_tomorrow_in_booking_context(self) -> None:
        resolved = resolve_date("kal appointment book karna hai", NOW)
        assert resolved is not None
        self.assertEqual(resolved.iso, "2026-12-14")
        self.assertIn("tomorrow", resolved.note or "")

    def test_kal_can_mean_yesterday_with_past_context(self) -> None:
        resolved = resolve_date("kal gaya tha", NOW)
        assert resolved is not None
        self.assertEqual(resolved.iso, "2026-12-12")
        self.assertIn("yesterday", resolved.note or "")

    def test_parson(self) -> None:
        resolved = resolve_date("parson aana hai", NOW)
        assert resolved is not None
        self.assertEqual(resolved.iso, "2026-12-15")

    def test_next_friday(self) -> None:
        resolved = resolve_date("next Friday", NOW)
        assert resolved is not None
        self.assertEqual(resolved.iso, "2026-12-18")

    def test_explicit_iso_date(self) -> None:
        resolved = resolve_date("2027-01-05 ko", NOW)
        assert resolved is not None
        self.assertEqual(resolved.iso, "2027-01-05")

    def test_spoken_confirmation_includes_real_date(self) -> None:
        resolved = resolve_date("kal", NOW)
        assert resolved is not None
        self.assertIn("Monday, 14 December 2026", resolved.spoken)

    def test_time_formats(self) -> None:
        self.assertEqual(resolve_time("3 baje"), "15:00")
        self.assertEqual(resolve_time("10:30"), "10:30")
        self.assertEqual(resolve_time("saadhe 4"), "16:30")
        self.assertEqual(resolve_time("4 pm"), "16:00")
        self.assertEqual(spoken_time("15:30"), "3:30 PM")


if __name__ == "__main__":
    unittest.main()
