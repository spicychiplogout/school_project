"""Speech-to-Text (STT) module for streaming audio transcription."""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable, Protocol

from core.bus import BusEvent, MainBus
from core.channels import Channels


@dataclass(frozen=True, slots=True)
class TranscriptionResult:
    text: str
    confidence: float = 1.0
    is_final: bool = True
    speaker: str = "interviewer"


class STTBackend(Protocol):
    async def transcribe_chunk(self, audio_bytes: bytes) -> TranscriptionResult: ...


class DefaultSTTBackend:
    """Lightweight fallback backend that decodes UTF-8 text chunks for local testing."""

    async def transcribe_chunk(self, audio_bytes: bytes) -> TranscriptionResult:
        try:
            text = audio_bytes.decode("utf-8").strip()
        except UnicodeDecodeError:
            return TranscriptionResult(text="", confidence=0.1, is_final=True)
        if not text:
            return TranscriptionResult(text="", confidence=0.2, is_final=True)
        return TranscriptionResult(text=text, confidence=0.95, is_final=True)


class STTModule:
    """Subscribes to media.audio_chunk and publishes timestamped transcripts."""

    def __init__(
        self,
        bus: MainBus,
        backend: STTBackend | None = None,
        min_confidence: float = 0.5,
    ) -> None:
        self._bus = bus
        self._backend = backend or DefaultSTTBackend()
        self._min_confidence = min_confidence
        self._unsubscribe: Callable[[], None] | None = None

    def start(self) -> None:
        if self._unsubscribe is None:
            self._unsubscribe = self._bus.subscribe(
                Channels.MEDIA_AUDIO_CHUNK, self._on_audio_chunk
            )

    def stop(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None

    async def _on_audio_chunk(self, event: BusEvent) -> None:
        data = event.payload.get("data")
        if not isinstance(data, (bytes, bytearray)):
            return
        timestamp = float(event.payload.get("timestamp", time.time()))
        await self.process_audio(bytes(data), timestamp=timestamp)

    async def process_audio(self, audio_bytes: bytes, timestamp: float | None = None) -> dict:
        ts = timestamp if timestamp is not None else time.time()
        result = await self._backend.transcribe_chunk(audio_bytes)
        intelligible = (
            result.confidence >= self._min_confidence and bool(result.text.strip())
        )
        warning = (
            None
            if intelligible
            else "Речь неразборчива или слишком тихая, проверьте источник звука."
        )

        payload = {
            "text": result.text,
            "confidence": result.confidence,
            "intelligible": intelligible,
            "is_final": result.is_final,
            "speaker": result.speaker,
            "timestamp": ts,
            "warning": warning,
        }
        await self._bus.publish(Channels.STT_TRANSCRIPT_UPDATE, payload)
        return payload
