from __future__ import annotations

import unittest

from frontdesk.agent import Agent
from frontdesk.dates import Clock
from frontdesk.store import Store

NOW = "2026-12-13T10:00:00+05:30"


class AgentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store = Store(":memory:")
        self.agent = Agent(self.store, Clock.fixed(NOW))

    def tearDown(self) -> None:
        self.store.close()

    def test_full_booking_requires_confirmation(self) -> None:
        self.agent.handle("mera naam Asha hai")
        result = self.agent.handle("kal 3 baje appointment book karo")
        self.assertEqual(result.state, "confirming")
        self.assertEqual(self.store.find_appointments(status="booked"), [])
        result = self.agent.handle("haan")
        self.assertEqual(result.state, "booked")
        booked = self.store.find_appointments(status="booked")
        self.assertEqual(len(booked), 1)
        self.assertEqual(booked[0]["date"], "2026-12-14")
        self.assertEqual(booked[0]["time"], "15:00")

    def test_cannot_book_before_name_date_time(self) -> None:
        result = self.agent.handle("book appointment")
        self.assertEqual(result.state, "collecting")
        self.assertIn("name", result.reply.lower())
        self.assertEqual(self.store.find_appointments(status="booked"), [])

    def test_interrupted_confirmation_never_writes(self) -> None:
        self.agent.handle("mera naam Asha hai")
        self.agent.handle("kal 3 baje book karo")
        self.assertTrue(self.agent.state.confirmation_delivered)
        self.agent.interrupt()
        self.assertFalse(self.agent.state.confirmation_delivered)
        result = self.agent.handle("haan")
        self.assertNotEqual(result.state, "booked")
        self.assertEqual(self.store.find_appointments(status="booked"), [])
        result = self.agent.handle("haan")
        self.assertEqual(result.state, "booked")
        self.assertEqual(len(self.store.find_appointments(status="booked")), 1)

    def test_correction_before_confirmation(self) -> None:
        self.agent.handle("mera naam Asha hai")
        self.agent.handle("kal 3 baje book karo")
        result = self.agent.handle("nahi, 4 baje")
        self.assertEqual(result.state, "confirming")
        self.assertEqual(self.agent.state.time, "16:00")
        self.agent.handle("haan")
        self.assertEqual(self.store.find_appointments(status="booked")[0]["time"], "16:00")

    def test_two_failed_understandings_handoff(self) -> None:
        self.agent.handle("[noise]")
        self.assertNotEqual(self.agent.state.phase, "handoff")
        result = self.agent.handle("[noise]")
        self.assertTrue(result.handoff)
        self.assertEqual(self.agent.state.phase, "handoff")
        self.assertIn("reason", self.agent.state.summary())

    def test_emergency_handoff(self) -> None:
        result = self.agent.handle("chest pain ho raha hai")
        self.assertTrue(result.handoff)
        self.assertEqual(self.agent.state.handoff_reason, "emergency phrase")

    def test_cancel_existing_appointment(self) -> None:
        self.agent.handle("mera naam Asha hai")
        self.agent.handle("kal 3 baje book karo")
        self.agent.handle("haan")
        appointment_id = self.agent.state.appointment_id
        result = self.agent.handle("cancel appointment")
        self.assertEqual(result.state, "cancelled")
        self.assertEqual(self.store.get(appointment_id)["status"], "cancelled")

    def test_kal_confirmation_says_actual_date(self) -> None:
        self.agent.handle("mera naam Asha hai")
        result = self.agent.handle("kal 3 baje book karo")
        self.assertIn("Monday, 14 December 2026", result.reply)


if __name__ == "__main__":
    unittest.main()
