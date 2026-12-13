from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .agent import Agent
from .dates import Clock
from .store import Store

WEB_DIR = Path(__file__).resolve().parent.parent / "web"

app = FastAPI(title="FrontDesk", version="0.1.0")
store = Store(os.getenv("FRONTDESK_DB", "frontdesk.db"))
clock = Clock.now()
sessions: dict[str, Agent] = {}


class NewSession(BaseModel):
    session_id: str | None = None
    now: str | None = Field(default=None, description="Fixed clock for tests, ISO datetime")


class TurnRequest(BaseModel):
    text: str


class SlotQuery(BaseModel):
    date: str
    doctor: str = "dr-sharma"


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.post("/sessions", status_code=201)
def create_session(payload: NewSession | None = None) -> dict:
    payload = payload or NewSession()
    session_clock = Clock.fixed(payload.now) if payload.now else clock
    agent = Agent(store, session_clock, session_id=payload.session_id)
    sessions[agent.session_id] = agent
    return {"session_id": agent.session_id, "state": agent.state.phase}


@app.get("/sessions/{session_id}")
def get_session(session_id: str) -> dict:
    agent = _session(session_id)
    return {"session_id": session_id, "state": agent.state.phase, "summary": agent.state.summary()}


@app.post("/sessions/{session_id}/turn")
def turn(session_id: str, payload: TurnRequest) -> dict:
    agent = _session(session_id)
    result = agent.handle(payload.text)
    return {
        "reply": result.reply,
        "state": result.state,
        "tool": result.tool,
        "tool_ok": result.tool_ok,
        "handoff": result.handoff,
        "appointment": result.appointment,
    }


@app.post("/sessions/{session_id}/interrupt")
def interrupt(session_id: str) -> dict:
    agent = _session(session_id)
    result = agent.interrupt()
    return {"state": result.state, "handoff": result.handoff}


@app.get("/slots")
def slots(date: str, doctor: str = "dr-sharma") -> list[dict]:
    return store.find_slots(date, doctor)


@app.get("/appointments")
def appointments(status: str | None = None) -> list[dict]:
    return store.find_appointments(status=status)


@app.get("/appointments/{appointment_id}")
def appointment(appointment_id: int) -> dict:
    found = store.get(appointment_id)
    if found is None:
        raise HTTPException(status_code=404, detail="appointment not found")
    return found


@app.get("/events")
def events(appointment_id: int | None = None) -> list[dict]:
    return store.list_events(appointment_id)


@app.websocket("/ws/{session_id}")
async def websocket_endpoint(websocket: WebSocket, session_id: str) -> None:
    await websocket.accept()
    agent = sessions.get(session_id)
    if agent is None:
        await websocket.close(code=4404)
        return
    try:
        while True:
            text = await websocket.receive_text()
            if text == "<interrupt>":
                agent.interrupt()
                await websocket.send_json({"interrupted": True})
                continue
            result = agent.handle(text)
            await websocket.send_json(
                {
                    "reply": result.reply,
                    "state": result.state,
                    "tool": result.tool,
                    "tool_ok": result.tool_ok,
                    "handoff": result.handoff,
                }
            )
    except WebSocketDisconnect:
        return


def _session(session_id: str) -> Agent:
    agent = sessions.get(session_id)
    if agent is None:
        raise HTTPException(status_code=404, detail="session not found")
    return agent
