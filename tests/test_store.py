from __future__ import annotations

import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor

from frontdesk.store import SlotTaken, Store


class StoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store = Store(":memory:")

    def tearDown(self) -> None:
        self.store.close()

    def test_book_and_find_slots(self) -> None:
        appointment, created = self.store.book("Asha", "2026-12-14", "15:00", idempotency_key="a")
        self.assertTrue(created)
        self.assertEqual(appointment["status"], "booked")
        slots = self.store.find_slots("2026-12-14")
        taken = [slot for slot in slots if slot["time"] == "15:00"][0]
        self.assertFalse(taken["available"])

    def test_double_booking_rejected(self) -> None:
        self.store.book("Asha", "2026-12-14", "15:00", idempotency_key="a")
        with self.assertRaises(SlotTaken):
            self.store.book("Ravi", "2026-12-14", "15:00", idempotency_key="b")

    def test_idempotent_book(self) -> None:
        first, created = self.store.book("Asha", "2026-12-14", "15:00", idempotency_key="same")
        second, created_again = self.store.book("Asha", "2026-12-14", "15:00", idempotency_key="same")
        self.assertTrue(created)
        self.assertFalse(created_again)
        self.assertEqual(first["id"], second["id"])
        self.assertEqual(len(self.store.find_appointments(status="booked")), 1)

    def test_cancel_is_idempotent(self) -> None:
        appointment, _ = self.store.book("Asha", "2026-12-14", "15:00")
        _, first = self.store.cancel(appointment["id"])
        _, second = self.store.cancel(appointment["id"])
        self.assertTrue(first)
        self.assertFalse(second)
        self.assertEqual(self.store.get(appointment["id"])["status"], "cancelled")

    def test_concurrent_requests_for_one_slot_give_one_booking(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(os.path.join(tmp, "frontdesk.db"))

            def attempt(index: int) -> str:
                try:
                    store.book(f"Patient{index}", "2026-12-14", "11:00", idempotency_key=f"k{index}")
                    return "booked"
                except SlotTaken:
                    return "taken"

            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(attempt, range(16)))
            self.assertEqual(results.count("booked"), 1)
            self.assertEqual(results.count("taken"), 15)
            self.assertEqual(len(store.find_appointments(date="2026-12-14", time="11:00", status="booked")), 1)
            store.close()


if __name__ == "__main__":
    unittest.main()
