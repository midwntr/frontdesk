from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Iterator

from .agent import Agent
from .speech import STT, TTS, AudioChunk


@dataclass(frozen=True)
class AudioFrame:
    speech_probability: float
    energy: float = 0.0


class BargeInDetector:
    """Distinguish caller barge-in from background noise.

    An interruption needs a sustained high speech probability while the agent
    is speaking. Background noise has energy but a low speech probability, so it
    does not cancel output.
    """

    def __init__(self, speech_threshold: float = 0.6, min_speech_frames: int = 3):
        self.speech_threshold = speech_threshold
        self.min_speech_frames = min_speech_frames
        self._speech_frames = 0

    def process(self, frame: AudioFrame, agent_speaking: bool) -> bool:
        if not agent_speaking:
            self._speech_frames = 0
            return False
        if frame.speech_probability >= self.speech_threshold:
            self._speech_frames += 1
        else:
            self._speech_frames = 0
        if self._speech_frames >= self.min_speech_frames:
            self._speech_frames = 0
            return True
        return False


@dataclass(frozen=True)
class VoiceTurn:
    transcript: str
    reply: str
    interrupted: bool
    state: str
    latency_ms: dict[str, float]


class VoicePipeline:
    """STT -> agent -> TTS with cancellable output.

    Audio is text payloads for the mock adapters, or real audio bytes for HTTP
    adapters. Latency is split into stt, agent, and tts_first_chunk.
    """

    def __init__(self, agent: Agent, stt: STT, tts: TTS, chunk_chars: int = 40):
        self.agent = agent
        self.stt = stt
        self.tts = tts
        self.chunk_chars = chunk_chars
        self._generation = 0
        self._speaking = False

    def speak(self, text: str) -> Iterator[str]:
        generation = self._generation
        self._speaking = True
        try:
            for start in range(0, len(text), self.chunk_chars):
                if generation != self._generation:
                    return
                yield text[start : start + self.chunk_chars]
        finally:
            self._speaking = False

    def interrupt(self) -> None:
        self._generation += 1
        self._speaking = False
        self.agent.interrupt()

    @property
    def speaking(self) -> bool:
        return self._speaking

    def run_turn(self, audio: str | bytes, interrupt: bool = False) -> VoiceTurn:
        started = time.perf_counter()
        transcript = self.stt.transcribe(audio)
        after_stt = time.perf_counter()
        turn = self.agent.handle(transcript.text)
        after_agent = time.perf_counter()
        chunk: AudioChunk = self.tts.synthesize(turn.reply)
        after_tts = time.perf_counter()

        interrupted = False
        if interrupt:
            self.interrupt()
            interrupted = True
        else:
            for _ in self.speak(turn.reply):
                pass

        latency = {
            "stt": round(transcript.latency_ms, 2),
            "agent": round((after_agent - after_stt) * 1000, 2),
            "tts_first_chunk": round(chunk.latency_ms, 2),
            "total": round((after_tts - started) * 1000, 2),
        }
        return VoiceTurn(
            transcript=transcript.text,
            reply=turn.reply,
            interrupted=interrupted,
            state=turn.state,
            latency_ms=latency,
        )
