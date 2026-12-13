from __future__ import annotations

from dataclasses import dataclass, field

REQUIRED_BOOKING_FIELDS = ("patient_name", "date", "time")

PHASES = {
    "greeting",
    "collecting",
    "confirming",
    "booked",
    "rescheduled",
    "cancelled",
    "handoff",
}


@dataclass
class ConversationState:
    """Explicit state machine for one call.

    The model can propose tool calls, but only this object decides whether they
    are allowed. A booking needs a name, a date, a time, and a confirmation that
    was actually delivered to the caller.
    """

    phase: str = "greeting"
    patient_name: str | None = None
    date: str | None = None
    time: str | None = None
    doctor: str = "dr-sharma"
    intent: str | None = None
    appointment_id: int | None = None
    confirmation_delivered: bool = False
    confirmed: bool = False
    misunderstandings: int = 0
    handoff_reason: str | None = None
    last_question: str | None = None
    date_note: str | None = None
    history: list[tuple[str, str]] = field(default_factory=list)

    def missing_booking_fields(self) -> list[str]:
        missing = []
        if not self.patient_name:
            missing.append("name")
        if not self.date:
            missing.append("date")
        if not self.time:
            missing.append("time")
        return missing

    def booking_ready(self) -> bool:
        return not self.missing_booking_fields()

    def can_book(self) -> bool:
        return self.booking_ready() and self.confirmation_delivered and self.confirmed

    def allowed_tools(self) -> set[str]:
        if self.phase == "handoff":
            return set()
        allowed = {"find_slots", "handoff"}
        if self.can_book():
            allowed.add("book")
        if self.appointment_id is not None:
            allowed.update({"reschedule", "cancel"})
        return allowed

    def interrupt(self) -> None:
        """Caller barged in: discard unconfirmed pending output."""
        if self.confirmation_delivered and not self.confirmed:
            self.confirmation_delivered = False
        self.last_question = None

    def summary(self) -> str:
        parts = [f"phase={self.phase}"]
        if self.patient_name:
            parts.append(f"name={self.patient_name}")
        if self.date:
            parts.append(f"date={self.date}")
        if self.time:
            parts.append(f"time={self.time}")
        if self.appointment_id is not None:
            parts.append(f"appointment={self.appointment_id}")
        if self.handoff_reason:
            parts.append(f"reason={self.handoff_reason}")
        if self.misunderstandings:
            parts.append(f"misunderstandings={self.misunderstandings}")
        return "; ".join(parts)
