from __future__ import annotations

import json
import os
import re
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Protocol

from .dates import Clock, resolve_date, resolve_time, spoken_time
from .state import ConversationState

YES_WORDS = {
    "yes",
    "yeah",
    "yep",
    "haan",
    "han",
    "ha",
    "confirm",
    "confirmed",
    "ok",
    "okay",
    "theek",
    "thik",
    "sahi",
    "correct",
    "bilkul",
    "zaroor",
}
NO_WORDS = {"no", "nahi", "na", "nope", "galat", "wrong", "mat", "never"}

EMERGENCY_PHRASES = (
    "emergency",
    "chest pain",
    "heart attack",
    "saans",
    "breathless",
    "can't breathe",
    "cant breathe",
    "accident",
    "unconscious",
    "bleeding",
    "stroke",
    "severe pain",
    "bahut dard",
)

HANDOFF_PHRASES = (
    "human",
    "real person",
    "agent",
    "insaan",
    "representative",
    "manager",
    "talk to someone",
    "clinic staff",
)

NAME_PATTERNS = (
    r"(?:my name is|mera naam|name is|this is|i am|main)\s+([A-Za-z\u0900-\u097F][A-Za-z\u0900-\u097F .'-]{1,40})",
)

NAME_STOPWORDS = {
    "hai",
    "hoon",
    "hun",
    "here",
    "speaking",
    "and",
    "please",
    "want",
    "wanted",
    "to",
    "book",
    "booking",
    "appointment",
    "chahiye",
    "kal",
    "aaj",
    "parson",
    "baje",
    "at",
    "on",
    "for",
    "my",
    "naam",
    "called",
}


@dataclass(frozen=True)
class LLMDecision:
    say: str
    tool: str | None = None
    arguments: dict[str, Any] = field(default_factory=dict)
    updates: dict[str, Any] = field(default_factory=dict)
    understood: bool = True
    handoff_reason: str | None = None


class LLM(Protocol):
    def plan(self, state: ConversationState, text: str, clock: Clock) -> LLMDecision: ...


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z']+", text.lower()))


def _clean_name(raw: str) -> str | None:
    words: list[str] = []
    for word in raw.strip().split():
        cleaned = word.strip(".,")
        if cleaned.lower() in NAME_STOPWORDS and words:
            break
        if cleaned.lower() in NAME_STOPWORDS and not words:
            continue
        words.append(cleaned)
        if len(words) == 3:
            break
    if not words:
        return None
    return " ".join(words).title()


def extract_name(text: str) -> str | None:
    for pattern in NAME_PATTERNS:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            name = _clean_name(match.group(1))
            if name:
                return name
    return None


def detect_intent(text: str) -> str | None:
    lowered = text.lower()
    if re.search(r"\b(cancel|radd|hata do|hataao)\b", lowered):
        return "cancel"
    if re.search(r"\b(reschedule|postpone|move|shift|change|aage|badal)\b", lowered):
        return "reschedule"
    if re.search(r"\b(book|booking|appointment|slot|milna|reserve|chahiye|time)\b", lowered):
        return "book"
    return None


class RuleLLM:
    """Deterministic Hindi-English rule parser used for offline tests and evals.

    It is deliberately simple and inspectable. Swap it for a real model through
    the LLM protocol; the state machine and tools stay the same.
    """

    def plan(self, state: ConversationState, text: str, clock: Clock) -> LLMDecision:
        lowered = text.lower().strip()
        tokens = _tokens(lowered)

        if not lowered or lowered in {"[noise]", "noise", "[silence]", "..."}:
            return LLMDecision(
                say="I'm still here. Could you say that again?",
                understood=False,
            )

        if any(phrase in lowered for phrase in EMERGENCY_PHRASES):
            return LLMDecision(
                say="This sounds urgent. I'm connecting you to clinic staff right now.",
                tool="handoff",
                arguments={"reason": "emergency phrase"},
                handoff_reason="emergency phrase",
            )

        if any(phrase in lowered for phrase in HANDOFF_PHRASES):
            return LLMDecision(
                say="Of course, connecting you to a person from the clinic.",
                tool="handoff",
                arguments={"reason": "caller requested a person"},
                handoff_reason="caller requested a person",
            )

        name = extract_name(text)
        resolved = resolve_date(text, clock)
        time_value = resolve_time(text)
        intent = detect_intent(text)
        yes = bool(tokens & YES_WORDS)
        no = bool(tokens & NO_WORDS)

        updates: dict[str, Any] = {}
        if name:
            updates["patient_name"] = name
        if resolved:
            updates["date"] = resolved.iso
            updates["date_note"] = resolved.note
        if time_value:
            updates["time"] = time_value
        if intent:
            updates["intent"] = intent

        if state.confirmation_delivered and not state.confirmed:
            if yes and not no:
                updates["confirmed"] = True
                return LLMDecision(say="Booking it now.", tool="book", updates=updates)
            if no:
                updates["confirmation_delivered"] = False
                updates["confirmed"] = False
                if not (name or resolved or time_value):
                    return LLMDecision(
                        say="No problem. What would you like to change?",
                        updates=updates,
                    )

        if yes and not no and state.booking_ready() and not state.confirmation_delivered:
            return LLMDecision(
                say=self._confirmation_prompt(state, updates, clock),
                updates={**updates, "confirmation_delivered": True, "confirmed": False},
            )

        if intent == "cancel":
            arguments = {}
            for key, value in (("patient_name", state.patient_name), ("date", state.date), ("time", state.time)):
                if value:
                    arguments[key] = value
            return LLMDecision(say="Okay, cancelling that appointment.", tool="cancel", arguments=arguments, updates=updates)

        if intent == "reschedule":
            if state.appointment_id is None:
                return LLMDecision(
                    say="I can move it. Which appointment is it, and what new date and time?",
                    updates=updates,
                )
            if not (state.date or resolved) or not (state.time or time_value):
                return LLMDecision(say="What new date and time works for you?", updates=updates)
            return LLMDecision(
                say="Moving it now.",
                tool="reschedule",
                arguments={"date": resolved.iso if resolved else state.date, "time": time_value or state.time},
                updates=updates,
            )

        if intent == "book" or name or resolved or time_value or state.phase in {"collecting", "confirming"}:
            merged = ConversationState(**{**state.__dict__})
            for key, value in updates.items():
                if hasattr(merged, key):
                    setattr(merged, key, value)
            missing = merged.missing_booking_fields()
            if missing:
                question = {
                    "name": "May I have your name, please?",
                    "date": "Which date would you like? You can say kal, parson, or a date.",
                    "time": "What time works for you?",
                }[missing[0]]
                return LLMDecision(say=question, updates={**updates, "phase": "collecting"})
            return LLMDecision(
                say=self._confirmation_prompt(merged, {}, clock),
                updates={**updates, "phase": "confirming", "confirmation_delivered": True, "confirmed": False},
            )

        if no:
            return LLMDecision(say="Okay. What would you like to do: book, move, or cancel?", understood=True)

        if re.search(r"\b(weather|joke|stock|movie|cricket|news)\b", lowered):
            return LLMDecision(
                say="I can only help with clinic appointments: booking, moving, cancelling, or connecting you to staff.",
                understood=True,
            )

        return LLMDecision(
            say="Sorry, I didn't catch that. Could you repeat it?",
            understood=False,
        )

    def _confirmation_prompt(self, state: ConversationState, updates: dict[str, Any], clock: Clock) -> str:
        patient = updates.get("patient_name", state.patient_name)
        date_iso = updates.get("date", state.date)
        time_value = updates.get("time", state.time)
        spoken = ""
        if date_iso:
            spoken = Clock.fixed(f"{date_iso}T09:00:00").now.strftime("%A, %d %B %Y")
        return (
            f"To confirm: {patient}, {spoken} at {spoken_time(time_value or '09:00')} "
            f"with Dr Sharma. Shall I book it?"
        )


class OpenAILLM:
    """Optional real LLM adapter. Only used when OPENAI_API_KEY is set.

    The model is asked for strict JSON and its proposal still goes through the
    same state machine and tools, so it cannot bypass confirmation.
    """

    def __init__(self, model: str | None = None, endpoint: str | None = None):
        self.api_key = os.getenv("OPENAI_API_KEY")
        self.model = model or os.getenv("OPENAI_MODEL", "gpt-4o-mini")
        self.endpoint = endpoint or os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1") + "/chat/completions"

    def plan(self, state: ConversationState, text: str, clock: Clock) -> LLMDecision:
        if not self.api_key:
            raise RuntimeError("OPENAI_API_KEY is not set")
        system = (
            "You are a clinic front desk agent for Hindi-English callers. "
            "Reply with JSON only: {\"say\": str, \"tool\": str|null, \"arguments\": {}, "
            "\"updates\": {}, \"understood\": bool}. Tools: find_slots, book, reschedule, cancel, handoff. "
            "Never book without a delivered confirmation. "
            f"Current state: {state.summary()}. Today is {clock.today().isoformat()}."
        )
        payload = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": text},
            ],
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        request = urllib.request.Request(
            self.endpoint,
            data=json.dumps(payload).encode(),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            body = json.loads(response.read())
        parsed = json.loads(body["choices"][0]["message"]["content"])
        return LLMDecision(
            say=str(parsed.get("say", "")),
            tool=parsed.get("tool"),
            arguments=parsed.get("arguments") or {},
            updates=parsed.get("updates") or {},
            understood=bool(parsed.get("understood", True)),
        )
