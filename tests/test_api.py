from __future__ import annotations

import os
import unittest

os.environ.setdefault("FRONTDESK_DB", ":memory:")

from fastapi.testclient import TestClient  # noqa: E402

from frontdesk.api import app  # noqa: E402


class ApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_health(self) -> None:
        self.assertEqual(self.client.get("/health").json(), {"status": "ok"})

    def test_session_booking_flow(self) -> None:
        created = self.client.post("/sessions", json={"session_id": "api-test", "now": "2026-12-13T10:00:00+05:30"})
        self.assertEqual(created.status_code, 201)
        session_id = created.json()["session_id"]
        for text in ("mera naam Asha hai", "kal 3 baje book karo", "haan"):
            response = self.client.post(f"/sessions/{session_id}/turn", json={"text": text})
            self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["state"], "booked")
        appointments = self.client.get("/appointments", params={"status": "booked"}).json()
        self.assertTrue(any(item["patient_name"] == "Asha" for item in appointments))

    def test_unknown_session_is_404(self) -> None:
        response = self.client.post("/sessions/missing/turn", json={"text": "hello"})
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
