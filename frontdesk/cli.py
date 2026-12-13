from __future__ import annotations

import argparse

from .agent import Agent
from .dates import Clock
from .store import Store

DEMO_TURNS = [
    "hello",
    "mera naam Asha hai",
    "kal appointment book karna hai",
    "3 baje",
    "haan confirm karo",
    "cancel that appointment",
]

DEFAULT_NOW = "2026-12-13T10:00:00+05:30"


def demo(now: str = DEFAULT_NOW) -> None:
    store = Store(":memory:")
    agent = Agent(store, Clock.fixed(now))
    print(f"session {agent.session_id} now={now}")
    for text in DEMO_TURNS:
        result = agent.handle(text)
        print(f"caller: {text}")
        print(f"agent : {result.reply}  [state={result.state} tool={result.tool}]")
    print(agent.state.summary())
    store.close()


def serve() -> None:
    import uvicorn

    uvicorn.run("frontdesk.api:app", host="127.0.0.1", port=8000, reload=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="FrontDesk voice booking agent")
    parser.add_argument("command", choices=["demo", "serve"], nargs="?", default="demo")
    parser.add_argument("--now", default=DEFAULT_NOW, help="Fixed clock for the demo")
    args = parser.parse_args()
    if args.command == "serve":
        serve()
    else:
        demo(args.now)


if __name__ == "__main__":
    main()
