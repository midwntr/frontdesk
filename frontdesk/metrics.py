from __future__ import annotations

import os
from dataclasses import dataclass

from .dates import Clock, resolve_date, resolve_time


def percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, round(fraction * (len(ordered) - 1))))
    return ordered[index]


def latency_summary(rows: list[dict[str, float]]) -> dict[str, dict[str, float]]:
    stages = sorted({key for row in rows for key in row})
    summary: dict[str, dict[str, float]] = {}
    for stage in stages:
        values = [row[stage] for row in rows if stage in row]
        summary[stage] = {
            "p50": round(percentile(values, 0.50), 2),
            "p95": round(percentile(values, 0.95), 2),
        }
    return summary


def entity_errors(expected: dict[str, str], transcript: str, clock: Clock) -> dict[str, bool]:
    """Return which of name/date/time survived STT, using downstream extraction."""
    errors: dict[str, bool] = {}
    lowered = transcript.lower()
    if "name" in expected:
        errors["name"] = expected["name"].lower() not in lowered
    if "date" in expected:
        resolved = resolve_date(transcript, clock)
        errors["date"] = resolved is None or resolved.iso != expected["date"]
    if "time" in expected:
        resolved_time = resolve_time(transcript)
        errors["time"] = resolved_time != expected["time"]
    return errors


@dataclass(frozen=True)
class CostModel:
    """Illustrative per-unit prices for the mock pipeline.

    These are configuration defaults, not vendor quotes. Set the environment
    variables to match a real provider before making cost claims.
    """

    stt_per_minute: float = 0.006
    llm_input_per_1k: float = 0.00015
    llm_output_per_1k: float = 0.0006
    tts_per_1k_chars: float = 0.015

    @classmethod
    def from_env(cls) -> "CostModel":
        return cls(
            stt_per_minute=float(os.getenv("COST_STT_PER_MINUTE", cls.stt_per_minute)),
            llm_input_per_1k=float(os.getenv("COST_LLM_INPUT_PER_1K", cls.llm_input_per_1k)),
            llm_output_per_1k=float(os.getenv("COST_LLM_OUTPUT_PER_1K", cls.llm_output_per_1k)),
            tts_per_1k_chars=float(os.getenv("COST_TTS_PER_1K_CHARS", cls.tts_per_1k_chars)),
        )

    def per_call(self, audio_seconds: float, input_tokens: int, output_tokens: int, tts_chars: int) -> float:
        return round(
            audio_seconds / 60 * self.stt_per_minute
            + input_tokens / 1000 * self.llm_input_per_1k
            + output_tokens / 1000 * self.llm_output_per_1k
            + tts_chars / 1000 * self.tts_per_1k_chars,
            6,
        )
