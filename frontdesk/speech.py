from __future__ import annotations

import base64
import json
import os
import urllib.request
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class Transcript:
    text: str
    confidence: float
    latency_ms: float


@dataclass(frozen=True)
class AudioChunk:
    data: bytes
    sample_rate: int
    latency_ms: float


class STT(Protocol):
    def transcribe(self, audio: str | bytes) -> Transcript: ...


class TTS(Protocol):
    def synthesize(self, text: str) -> AudioChunk: ...


class MockSTT:
    """Offline speech-to-text simulator.

    Audio is represented as the reference transcript plus deterministic
    corruptions (for example a common name misspelling). This is clearly a mock,
    not a speech model, and it keeps the eval reproducible with no API key.
    """

    def __init__(self, corruptions: dict[str, str] | None = None, latency_ms: float = 120.0):
        self.corruptions = corruptions or {}
        self.latency_ms = latency_ms

    def transcribe(self, audio: str | bytes) -> Transcript:
        text = audio.decode() if isinstance(audio, bytes) else audio
        for wrong, right in self.corruptions.items():
            text = text.replace(right, wrong)
        return Transcript(text=text, confidence=0.92 if text else 0.0, latency_ms=self.latency_ms)


class MockTTS:
    """Offline text-to-speech simulator with a deterministic latency model."""

    def __init__(self, base_latency_ms: float = 90.0, per_char_ms: float = 1.1, chunk_chars: int = 40):
        self.base_latency_ms = base_latency_ms
        self.per_char_ms = per_char_ms
        self.chunk_chars = chunk_chars

    def first_chunk_latency_ms(self, text: str) -> float:
        first = text[: self.chunk_chars] if text else ""
        return self.base_latency_ms + self.per_char_ms * len(first)

    def synthesize(self, text: str) -> AudioChunk:
        return AudioChunk(
            data=text.encode(),
            sample_rate=16000,
            latency_ms=self.first_chunk_latency_ms(text),
        )


class HttpSTT:
    """Optional real STT adapter: POST base64 audio to STT_ENDPOINT."""

    def __init__(self, endpoint: str | None = None, api_key: str | None = None):
        self.endpoint = endpoint or os.getenv("STT_ENDPOINT")
        self.api_key = api_key or os.getenv("STT_API_KEY")

    def transcribe(self, audio: str | bytes) -> Transcript:
        if not self.endpoint:
            raise RuntimeError("STT_ENDPOINT is not set")
        payload = {
            "audio": base64.b64encode(audio.encode() if isinstance(audio, str) else audio).decode(),
            "sample_rate": 16000,
        }
        request = urllib.request.Request(
            self.endpoint,
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key or ''}"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            body = json.loads(response.read())
        return Transcript(body.get("text", ""), float(body.get("confidence", 0.0)), float(body.get("latency_ms", 0.0)))


class HttpTTS:
    """Optional real TTS adapter: POST text to TTS_ENDPOINT."""

    def __init__(self, endpoint: str | None = None, api_key: str | None = None):
        self.endpoint = endpoint or os.getenv("TTS_ENDPOINT")
        self.api_key = api_key or os.getenv("TTS_API_KEY")

    def synthesize(self, text: str) -> AudioChunk:
        if not self.endpoint:
            raise RuntimeError("TTS_ENDPOINT is not set")
        request = urllib.request.Request(
            self.endpoint,
            data=json.dumps({"text": text}).encode(),
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key or ''}"},
        )
        with urllib.request.urlopen(request, timeout=30) as response:
            body = json.loads(response.read())
        return AudioChunk(base64.b64decode(body["audio"]), int(body.get("sample_rate", 16000)), float(body.get("latency_ms", 0.0)))


def default_stt() -> STT:
    return HttpSTT() if os.getenv("STT_ENDPOINT") else MockSTT()


def default_tts() -> TTS:
    return HttpTTS() if os.getenv("TTS_ENDPOINT") else MockTTS()
