from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class Slot:
    date: str
    time: str
    doctor: str
    available: bool


@dataclass(frozen=True)
class Appointment:
    id: int
    patient_name: str
    date: str
    time: str
    doctor: str
    status: str


@dataclass(frozen=True)
class ToolCall:
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ToolResult:
    name: str
    ok: bool
    data: dict[str, Any] = field(default_factory=dict)
    message: str = ""


@dataclass(frozen=True)
class TurnResult:
    reply: str
    state: str
    tool: str | None = None
    tool_ok: bool | None = None
    handoff: bool = False
    appointment: dict[str, Any] | None = None
