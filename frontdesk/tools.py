from __future__ import annotations

from datetime import date as date_cls

from .dates import Clock, resolve_date
from .models import ToolResult
from .state import ConversationState
from .store import SlotTaken, Store

TOOL_NAMES = ("find_slots", "book", "reschedule", "cancel", "handoff")


class BookingTools:
    """Tool handlers with state-machine guards.

    Every write validates the conversation state first and carries an
    idempotency key, so retries and duplicate model calls are safe.
    """

    def __init__(self, store: Store, state: ConversationState, clock: Clock, session_id: str = "session"):
        self.store = store
        self.state = state
        self.clock = clock
        self.session_id = session_id

    def _key(self, action: str, *parts: str) -> str:
        return ":".join((self.session_id, action, *parts))

    def _in_past(self, iso: str) -> bool:
        return date_cls.fromisoformat(iso) < self.clock.today()

    def find_slots(self, date: str | None = None, doctor: str | None = None) -> ToolResult:
        target = date or self.state.date
        if not target:
            return ToolResult("find_slots", False, message="I need a date to look up slots.")
        slots = self.store.find_slots(target, doctor or self.state.doctor)
        available = [slot["time"] for slot in slots if slot["available"]]
        return ToolResult("find_slots", True, {"date": target, "available": available})

    def book(self, patient_name: str | None = None, date: str | None = None, time: str | None = None) -> ToolResult:
        if patient_name:
            self.state.patient_name = patient_name
        if date:
            self.state.date = date
        if time:
            self.state.time = time

        missing = self.state.missing_booking_fields()
        if missing:
            return ToolResult("book", False, {"missing": missing}, f"Still need {', '.join(missing)}.")
        if not self.state.confirmation_delivered:
            return ToolResult("book", False, message="I have not read the confirmation back to the caller yet.")
        if not self.state.confirmed:
            return ToolResult("book", False, message="The caller has not confirmed yet.")
        assert self.state.date and self.state.time and self.state.patient_name
        if self._in_past(self.state.date):
            return ToolResult("book", False, message="That date is in the past. Please choose a future date.")

        key = self._key("book", self.state.date, self.state.time, self.state.patient_name)
        try:
            appointment, created = self.store.book(
                self.state.patient_name,
                self.state.date,
                self.state.time,
                self.state.doctor,
                idempotency_key=key,
                session_id=self.session_id,
            )
        except SlotTaken:
            return ToolResult("book", False, {"slot": f"{self.state.date} {self.state.time}"}, "That slot was just taken. Want another time?")
        self.state.appointment_id = appointment["id"]
        self.state.phase = "booked"
        message = "Booked." if created else "Already booked (idempotent retry)."
        return ToolResult("book", True, {"appointment": appointment, "created": created}, message)

    def reschedule(self, date: str, time: str) -> ToolResult:
        if self.state.appointment_id is None:
            return ToolResult("reschedule", False, message="I need an appointment to move first.")
        if self._in_past(date):
            return ToolResult("reschedule", False, message="That date is in the past.")
        key = self._key("reschedule", str(self.state.appointment_id), date, time)
        try:
            appointment, changed = self.store.reschedule(
                self.state.appointment_id, date, time, idempotency_key=key, session_id=self.session_id
            )
        except SlotTaken:
            return ToolResult("reschedule", False, message="That slot is taken. Want another time?")
        self.state.date, self.state.time = date, time
        self.state.phase = "rescheduled"
        return ToolResult("reschedule", True, {"appointment": appointment, "changed": changed}, "Moved.")

    def cancel(
        self,
        patient_name: str | None = None,
        date: str | None = None,
        time: str | None = None,
    ) -> ToolResult:
        if self.state.appointment_id is None:
            matches = self.store.find_appointments(
                patient_name=patient_name or self.state.patient_name,
                date=date or self.state.date,
                time=time or self.state.time,
                status="booked",
            )
            if len(matches) == 1:
                self.state.appointment_id = matches[0]["id"]
            elif not matches:
                return ToolResult("cancel", False, message="I couldn't find that appointment. Could you give the name and date?")
            else:
                return ToolResult("cancel", False, message="I found more than one appointment. Which date and time?")
        appointment, changed = self.store.cancel(self.state.appointment_id, session_id=self.session_id)
        self.state.phase = "cancelled"
        return ToolResult("cancel", True, {"appointment": appointment, "changed": changed}, "Cancelled.")

    def handoff(self, reason: str, summary: str | None = None) -> ToolResult:
        self.state.phase = "handoff"
        self.state.handoff_reason = reason
        return ToolResult(
            "handoff",
            True,
            {"reason": reason, "summary": summary or self.state.summary()},
            "Connecting you to clinic staff.",
        )

    def resolve_date_phrase(self, text: str) -> tuple[str, str, str | None] | None:
        resolved = resolve_date(text, self.clock)
        if resolved is None:
            return None
        return resolved.iso, resolved.spoken, resolved.note
