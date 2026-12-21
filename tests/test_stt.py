import unittest

from core.bus import BusEvent, MainBus
from core.channels import Channels
from core.modules.stt import STTModule, TranscriptionResult


class LowConfidenceBackend:
    async def transcribe_chunk(self, audio_bytes: bytes) -> TranscriptionResult:
        return TranscriptionResult(text="...", confidence=0.2, is_final=True)


class STTModuleTests(unittest.IsolatedAsyncioTestCase):
    async def test_transcribes_audio_chunk_with_timestamp(self) -> None:
        bus = MainBus()
        stt = STTModule(bus)
        stt.start()

        updates: list[BusEvent] = []
        bus.subscribe(Channels.STT_TRANSCRIPT_UPDATE, updates.append)

        await bus.publish(
            Channels.MEDIA_AUDIO_CHUNK,
            {"data": b"Tell me about your Python project", "timestamp": 1234.5},
        )

        self.assertEqual(len(updates), 1)
        payload = updates[0].payload
        self.assertEqual(payload["text"], "Tell me about your Python project")
        self.assertTrue(payload["intelligible"])
        self.assertEqual(payload["timestamp"], 1234.5)
        self.assertIsNone(payload["warning"])
        stt.stop()

    async def test_warns_on_unintelligible_speech(self) -> None:
        bus = MainBus()
        stt = STTModule(bus, backend=LowConfidenceBackend(), min_confidence=0.6)
        stt.start()

        updates: list[BusEvent] = []
        bus.subscribe(Channels.STT_TRANSCRIPT_UPDATE, updates.append)

        await bus.publish(Channels.MEDIA_AUDIO_CHUNK, {"data": b"noisy", "timestamp": 200.0})

        self.assertEqual(len(updates), 1)
        self.assertFalse(updates[0].payload["intelligible"])
        self.assertIsNotNone(updates[0].payload["warning"])
        stt.stop()


if __name__ == "__main__":
    unittest.main()
