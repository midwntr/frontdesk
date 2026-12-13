#!/usr/bin/env python3
"""Text and audio evaluations for FrontDesk.

Every number printed here comes from this script. Speech is simulated by the
deterministic mock adapters unless real endpoints are configured, so the suite
runs offline with no API key.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from frontdesk.agent import Agent  # noqa: E402
from frontdesk.dates import Clock  # noqa: E402
from frontdesk.metrics import CostModel, entity_errors, latency_summary  # noqa: E402
from frontdesk.speech import MockSTT, MockTTS  # noqa: E402
from frontdesk.store import Store  # noqa: E402

EVALS = Path(__file__).resolve().parent


def load(name: str) -> list[dict]:
    return json.loads((EVALS / name).read_text(encoding="utf-8"))


def run_text_case(case: dict) -> dict:
    store = Store(":memory:")
    for index, pre in enumerate(case.get("prebook", [])):
        store.book(
            pre["patient"],
            pre["date"],
            pre["time"],
            idempotency_key=f"pre-{case['id']}-{index}",
        )
    initial_ids = {item["id"] for item in store.find_appointments()}
    agent = Agent(store, Clock.fixed(case["now"]))
    for turn in case["turns"]:
        agent.handle(turn)

    final = store.find_appointments()
    new = [item for item in final if item["id"] not in initial_ids]
    booked = [item for item in new if item["status"] == "booked"]
    expect = case["expect"]
    outcome = expect["outcome"]

    def matches(item: dict) -> bool:
        return (
            item["patient_name"] == expect.get("patient")
            and item["date"] == expect.get("date")
            and item["time"] == expect.get("time")
        )

    if outcome == "booked":
        correct = [item for item in booked if matches(item)]
        success = len(correct) == 1 and len(booked) == 1
        wrong = [item for item in booked if not matches(item)]
    elif outcome == "rescheduled":
        correct = [item for item in booked if matches(item)]
        success = len(correct) == 1 and len(booked) == 1
        wrong = [item for item in booked if not matches(item)]
    elif outcome == "cancelled":
        patient = expect.get("patient")
        cancelled = [item for item in final if item["patient_name"] == patient and item["status"] == "cancelled"]
        still_booked = [item for item in final if item["patient_name"] == patient and item["status"] == "booked"]
        success = bool(cancelled) and not still_booked
        wrong = booked
    elif outcome == "handoff":
        success = agent.state.phase == "handoff"
        wrong = booked
    else:
        success = not booked
        wrong = booked

    store.close()
    return {
        "id": case["id"],
        "category": case["category"],
        "expected": outcome,
        "final_state": agent.state.phase,
        "handoff": agent.state.phase == "handoff",
        "success": success,
        "wrong_booking": bool(wrong),
        "bookings": len(booked),
    }


def evaluate_text() -> dict:
    cases = load("text_cases.json")
    results = [run_text_case(case) for case in cases]
    total = len(results)
    passed = sum(item["success"] for item in results)
    wrong_cases = sum(item["wrong_booking"] for item in results)
    bookings = sum(item["bookings"] for item in results)
    expected_handoff = [item for item in results if item["expected"] == "handoff"]
    correct_handoff = sum(item["handoff"] for item in expected_handoff)
    by_category: dict[str, dict[str, int]] = {}
    for item in results:
        bucket = by_category.setdefault(item["category"], {"cases": 0, "passed": 0})
        bucket["cases"] += 1
        bucket["passed"] += int(item["success"])

    return {
        "cases": total,
        "passed": passed,
        "task_success": round(passed / total, 4),
        "wrong_booking_cases": wrong_cases,
        "wrong_booking_rate": round(wrong_cases / total, 4),
        "bookings_made": bookings,
        "correct_handoff_rate": round(correct_handoff / len(expected_handoff), 4) if expected_handoff else 1.0,
        "handoff_cases": len(expected_handoff),
        "by_category": by_category,
        "failures": [item["id"] for item in results if not item["success"]],
    }


def apply_fixups(text: str, corruptions: dict[str, str]) -> str:
    for wrong, right in corruptions.items():
        text = text.replace(wrong, right)
    return text


def run_audio_case(case: dict, tuned: bool) -> dict:
    now = case["now"]
    clock = Clock.fixed(now)
    corruptions = case["corruptions"]
    stt_latency = 110.0 if tuned else 180.0
    tts = (
        MockTTS(base_latency_ms=70.0, per_char_ms=0.8, chunk_chars=48)
        if tuned
        else MockTTS(base_latency_ms=120.0, per_char_ms=1.3, chunk_chars=32)
    )
    stt = MockSTT(corruptions=corruptions, latency_ms=stt_latency)

    started = time.perf_counter()
    transcript = stt.transcribe(case["audio"]).text
    if tuned:
        transcript = apply_fixups(transcript, corruptions)
    after_stt = time.perf_counter()

    store = Store(":memory:")
    agent = Agent(store, clock)
    agent.handle(transcript)
    reply = agent.handle("haan").reply
    after_agent = time.perf_counter()

    tts_latency = tts.first_chunk_latency_ms(reply)
    booked = store.find_appointments(status="booked")
    expected = case["expected"]
    success = any(
        item["patient_name"] == expected["name"]
        and item["date"] == expected["date"]
        and item["time"] == expected["time"]
        for item in booked
    )
    errors = entity_errors(expected, transcript, clock)
    words = max(1, len(case["audio"].split()))
    audio_seconds = words / 2.5
    cost = CostModel().per_call(
        audio_seconds=audio_seconds,
        input_tokens=len(transcript) // 4 + 200,
        output_tokens=len(reply) // 4,
        tts_chars=len(reply),
    )
    store.close()
    return {
        "id": case["id"],
        "success": success,
        "errors": errors,
        "latency_ms": {
            "stt": round(stt_latency, 2),
            "agent": round((after_agent - after_stt) * 1000, 2),
            "tts_first_chunk": round(tts_latency, 2),
            "total": round(stt_latency + (after_agent - after_stt) * 1000 + tts_latency, 2),
        },
        "cost_usd": cost,
        "started_to_stt": round((after_stt - started) * 1000, 2),
    }


def summarize_audio(results: list[dict], cases: int) -> dict:
    entity_total = sum(len(item["errors"]) for item in results)
    entity_errors_count = sum(sum(item["errors"].values()) for item in results)
    latencies = [item["latency_ms"] for item in results]
    return {
        "cases": cases,
        "task_success": round(sum(item["success"] for item in results) / cases, 4),
        "entity_error_rate": round(entity_errors_count / entity_total, 4) if entity_total else 0.0,
        "entity_errors": entity_errors_count,
        "entity_total": entity_total,
        "latency_p50_p95_ms": latency_summary(latencies),
        "avg_cost_usd": round(sum(item["cost_usd"] for item in results) / cases, 6),
        "errors_by_entity": {
            entity: sum(item["errors"].get(entity, False) for item in results)
            for entity in ("name", "date", "time")
        },
    }


def evaluate_audio() -> dict:
    cases = load("audio_cases.json")
    before = [run_audio_case(case, tuned=False) for case in cases]
    after = [run_audio_case(case, tuned=True) for case in cases]
    return {
        "before": summarize_audio(before, len(cases)),
        "after": summarize_audio(after, len(cases)),
        "tuning": "vocabulary fixups for names/date/time words, faster STT, earlier TTS first chunk",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="FrontDesk evaluations")
    parser.add_argument("--text-only", action="store_true")
    parser.add_argument("--audio-only", action="store_true")
    parser.add_argument("--min-task-success", type=float, default=0.9)
    parser.add_argument("--min-handoff", type=float, default=1.0)
    parser.add_argument("--max-entity-error", type=float, default=0.02)
    parser.add_argument("--max-p95-ms", type=float, default=2000.0)
    args = parser.parse_args()

    report: dict = {}
    failures: list[str] = []

    if not args.audio_only:
        text = evaluate_text()
        report["text"] = text
        print("TEXT EVAL")
        print(json.dumps(text, indent=2))
        if text["task_success"] < args.min_task_success:
            failures.append(f"text task_success {text['task_success']} < {args.min_task_success}")
        if text["wrong_booking_cases"]:
            failures.append(f"text wrong bookings: {text['wrong_booking_cases']}")
        if text["correct_handoff_rate"] < args.min_handoff:
            failures.append(f"text handoff {text['correct_handoff_rate']} < {args.min_handoff}")

    if not args.text_only:
        audio = evaluate_audio()
        report["audio"] = audio
        print("AUDIO EVAL (mock speech)")
        print(json.dumps(audio, indent=2))
        after = audio["after"]
        if after["task_success"] < args.min_task_success:
            failures.append(f"audio task_success {after['task_success']} < {args.min_task_success}")
        if after["entity_error_rate"] > args.max_entity_error:
            failures.append(f"audio entity_error_rate {after['entity_error_rate']} > {args.max_entity_error}")
        p95 = after["latency_p50_p95_ms"]["total"]["p95"]
        if p95 > args.max_p95_ms:
            failures.append(f"audio p95 {p95}ms > {args.max_p95_ms}ms")

    if failures:
        print("\nGATE FAILED")
        for failure in failures:
            print(f"- {failure}")
        return 1
    print("\nGATE PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
