from __future__ import annotations

import unittest

from frontdesk.agent import Agent
from frontdesk.dates import Clock
from frontdesk.speech import MockSTT, MockTTS
from frontdesk.store import Store
from frontdesk.voice import AudioFrame, BargeInDetector, VoicePipeline

NOW = "2026-12-13T10:00:00+05:30"


class VoiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store = Store(":memory:")
        self.agent = Agent(self.store, Clock.fixed(NOW))
        self.pipeline = VoicePipeline(self.agent, MockSTT(), MockTTS(chunk_chars=5))

    def tearDown(self) -> None:
        self.store.close()

    def test_background_noise_is_not_an_interruption(self) -> None:
        detector = BargeInDetector()
        results = [detector.process(AudioFrame(speech_probability=0.1, energy=0.9), agent_speaking=True) for _ in range(5)]
        self.assertFalse(any(results))

    def test_sustained_speech_is_an_interruption(self) -> None:
        detector = BargeInDetector()
        results = [detector.process(AudioFrame(speech_probability=0.85, energy=0.4), agent_speaking=True) for _ in range(3)]
        self.assertEqual(results, [False, False, True])

    def test_interrupt_cancels_pending_output(self) -> None:
        chunks = self.pipeline.speak("this is a long agent reply that should be cancelled")
        first = next(chunks)
        self.assertTrue(first)
        self.pipeline.interrupt()
        self.assertEqual(list(chunks), [])

    def test_pipeline_turn_reports_stage_latency(self) -> None:
        result = self.pipeline.run_turn("mera naam Asha hai")
        self.assertEqual(result.state, "collecting")
        self.assertIn("stt", result.latency_ms)
        self.assertIn("tts_first_chunk", result.latency_ms)
        self.assertGreater(result.latency_ms["total"], 0)

    def test_mock_stt_applies_deterministic_corruption(self) -> None:
        stt = MockSTT(corruptions={"Sidhan": "Siddhant"})
        transcript = stt.transcribe("mera naam Siddhant hai")
        self.assertIn("Sidhan", transcript.text)

    def test_interrupted_voice_turn_marks_interrupted(self) -> None:
        result = self.pipeline.run_turn("mera naam Asha hai", interrupt=True)
        self.assertTrue(result.interrupted)


if __name__ == "__main__":
    unittest.main()
