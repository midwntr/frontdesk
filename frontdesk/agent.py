from __future__ import annotations

import uuid

from .dates import Clock, spoken_time
from .llm import LLM, RuleLLM
from .models import ToolResult, TurnResult
from .state import ConversationState
from .store import Store
from .tools import BookingTools

INTERRUPT_TOKEN = "<interrupt>"


class Agent:
    """Text agent: LLM proposal -> state machine -> guarded tools."""

    def __init__(
        self,
        store: Store,
        clock: Clock,
        llm: LLM | None = None,
        session_id: str | None = None,
    ):
        self.store = store
        self.clock = clock
        self.llm = llm or RuleLLM()
        self.session_id = session_id or uuid.uuid4().hex[:12]
        self.state = ConversationState()
        self.tools = BookingTools(store, self.state, clock, self.session_id)

    def interrupt(self) -> TurnResult:
        self.state.interrupt()
        return TurnResult(
            reply="",
            state=self.state.phase,
            handoff=self.state.phase == "handoff",
        )

    def handle(self, text: str) -> TurnResult:
        if text.strip() == INTERRUPT_TOKEN:
            return self.interrupt()
        if self.state.phase == "handoff":
            reply = "Clinic staff will take over from here."
            return TurnResult(reply=reply, state="handoff", handoff=True)

        self.state.history.append(("caller", text))
        decision = self.llm.plan(self.state, text, self.clock)

        for key, value in decision.updates.items():
            if hasattr(self.state, key):
                setattr(self.state, key, value)

        if decision.understood:
            self.state.misunderstandings = 0
        else:
            self.state.misunderstandings += 1

        tool_result: ToolResult | None = None
        if decision.tool and self.state.phase != "handoff":
            tool_result = self._run_tool(decision.tool, decision.arguments)

        if self.state.misunderstandings >= 2 and self.state.phase != "handoff":
            tool_result = self.tools.handoff("two failed understandings")
            reply = "I'm having trouble understanding. Connecting you to clinic staff."
        elif tool_result is not None:
            reply = self._reply_for(decision.say, tool_result)
        else:
            reply = decision.say

        if self.state.phase == "booked" and self.state.date and self.state.time:
            reply = (
                f"Booked. You're confirmed for {self._spoken_date(self.state.date)} "
                f"at {spoken_time(self.state.time)} with Dr Sharma. Anything else?"
            )
        elif self.state.phase == "rescheduled" and self.state.date and self.state.time:
            reply = f"Moved. Your new slot is {self._spoken_date(self.state.date)} at {spoken_time(self.state.time)}."

        self.state.history.append(("agent", reply))
        self.state.last_question = reply
        appointment = tool_result.data.get("appointment") if tool_result and tool_result.ok else None
        return TurnResult(
            reply=reply,
            state=self.state.phase,
            tool=tool_result.name if tool_result else None,
            tool_ok=tool_result.ok if tool_result else None,
            handoff=self.state.phase == "handoff",
            appointment=appointment,
        )

    def _run_tool(self, name: str, arguments: dict) -> ToolResult:
        if name == "find_slots":
            return self.tools.find_slots(**{k: v for k, v in arguments.items() if k in {"date", "doctor"}})
        if name == "book":
            return self.tools.book(**{k: v for k, v in arguments.items() if k in {"patient_name", "date", "time"}})
        if name == "reschedule":
            return self.tools.reschedule(**{k: v for k, v in arguments.items() if k in {"date", "time"}})
        if name == "cancel":
            return self.tools.cancel(**{
                k: v for k, v in arguments.items() if k in {"patient_name", "date", "time"}
            })
        if name == "handoff":
            return self.tools.handoff(
                arguments.get("reason", "requested"),
                arguments.get("summary"),
            )
        return ToolResult(name, False, message=f"Unknown tool {name}.")

    def _reply_for(self, say: str, result: ToolResult) -> str:
        if not result.ok:
            return result.message or say
        if result.name == "find_slots":
            slots = result.data.get("available", [])
            if not slots:
                return f"No open slots on {result.data.get('date')}. Want another date?"
            return f"Open slots on {result.data.get('date')}: " + ", ".join(slots[:6]) + ". Which time?"
        if result.name == "handoff":
            return say or result.message
        if result.name in {"book", "reschedule", "cancel"}:
            return say or result.message
        return say

    def _spoken_date(self, iso: str) -> str:
        from datetime import date

        return date.fromisoformat(iso).strftime("%A, %d %B %Y")
