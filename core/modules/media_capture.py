"""Media Capture module: audio and screen/window capture with privacy controls."""

from __future__ import annotations

import asyncio
import hashlib
import time
from dataclasses import dataclass
from typing import Any, Callable, Protocol

from core.bus import BusEvent, MainBus
from core.channels import Channels


@dataclass(slots=True)
class AudioSource:
    id: str
    name: str
    kind: str  # "microphone" | "system"


@dataclass(slots=True)
class VideoSource:
    id: str
    title: str
    kind: str  # "window" | "region" | "screen"
    is_own_window: bool = False


class AudioBackend(Protocol):
    async def read_chunk(self, source: AudioSource) -> bytes | None: ...


class VideoBackend(Protocol):
    async def read_frame(self, source: VideoSource) -> dict[str, Any] | None: ...


class MediaCaptureModule:
    """Manages independent audio/video capture streams and publishes them to MainBus."""

    def __init__(
        self,
        bus: MainBus,
        audio_backend: AudioBackend | None = None,
        video_backend: VideoBackend | None = None,
        poll_interval_s: float = 0.25,
    ) -> None:
        self._bus = bus
        self._audio_backend = audio_backend
        self._video_backend = video_backend
        self._poll_interval_s = poll_interval_s

        self._audio_status = "stopped"
        self._video_status = "stopped"
        self._audio_source = AudioSource(id="default-mic", name="Default Microphone", kind="microphone")
        self._video_source = VideoSource(id="primary-screen", title="Primary Screen", kind="screen")
        self._excluded_windows: set[str] = {"ai-interview-hud"}
        self._last_frame_hash: str | None = None
        self._unsubscribe: Callable[[], None] | None = None
        self._task: asyncio.Task[None] | None = None
        self._updating_status = False

    def start(self) -> None:
        if self._unsubscribe is None:
            self._unsubscribe = self._bus.subscribe(Channels.MEDIA_STATUS, self._on_media_status)
        if self._task is None and (self._audio_backend is not None or self._video_backend is not None):
            self._task = asyncio.create_task(self._capture_loop())

    async def stop(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            self._task = None

    async def _on_media_status(self, event: BusEvent) -> None:
        if self._updating_status:
            return
        payload = event.payload
        audio = payload.get("audio")
        video = payload.get("video")
        if audio in ("active", "paused", "stopped"):
            self._audio_status = audio
        if video in ("active", "paused", "stopped"):
            self._video_status = video
        if "excluded_windows" in payload and isinstance(payload["excluded_windows"], list):
            self._excluded_windows = {str(w) for w in payload["excluded_windows"]}

    async def _publish_status(self) -> None:
        self._updating_status = True
        try:
            await self._bus.publish(
                Channels.MEDIA_STATUS,
                {
                    "audio": self._audio_status,
                    "video": self._video_status,
                    "audio_source": {
                        "id": self._audio_source.id,
                        "name": self._audio_source.name,
                        "kind": self._audio_source.kind,
                    },
                    "video_source": {
                        "id": self._video_source.id,
                        "title": self._video_source.title,
                        "kind": self._video_source.kind,
                    },
                    "excluded_windows": sorted(self._excluded_windows),
                },
            )
        finally:
            self._updating_status = False

    async def select_audio_source(self, source: AudioSource) -> None:
        self._audio_source = source
        await self._publish_status()

    async def select_video_source(self, source: VideoSource) -> None:
        if source.is_own_window or source.id in self._excluded_windows:
            await self._publish_error("video", "Cannot capture excluded own application window")
            return
        self._video_source = source
        self._last_frame_hash = None
        await self._publish_status()

    def exclude_window(self, window_id: str) -> None:
        self._excluded_windows.add(window_id)

    async def start_audio(self) -> None:
        self._audio_status = "active"
        await self._publish_status()

    async def pause_audio(self) -> None:
        self._audio_status = "paused"
        await self._publish_status()

    async def stop_audio(self) -> None:
        self._audio_status = "stopped"
        await self._publish_status()

    async def start_video(self) -> None:
        if self._video_source.is_own_window or self._video_source.id in self._excluded_windows:
            await self._publish_error("video", "Selected video source is excluded from capture")
            return
        self._video_status = "active"
        await self._publish_status()

    async def pause_video(self) -> None:
        self._video_status = "paused"
        await self._publish_status()

    async def stop_video(self) -> None:
        self._video_status = "stopped"
        self._last_frame_hash = None
        await self._publish_status()

    async def _publish_error(self, stream: str, message: str) -> None:
        self._updating_status = True
        try:
            await self._bus.publish(
                Channels.MEDIA_STATUS,
                {
                    "audio": self._audio_status,
                    "video": self._video_status,
                    "error": {"stream": stream, "message": message},
                },
            )
        finally:
            self._updating_status = False

    async def push_audio_chunk(self, data: bytes, timestamp: float | None = None) -> bool:
        """Publish an audio chunk if audio capture is explicitly active."""
        if self._audio_status != "active" or not data:
            return False
        await self._bus.publish(
            Channels.MEDIA_AUDIO_CHUNK,
            {
                "source_id": self._audio_source.id,
                "source_kind": self._audio_source.kind,
                "size_bytes": len(data),
                "data": data,
                "timestamp": timestamp if timestamp is not None else time.time(),
            },
        )
        return True

    async def push_video_frame(
        self,
        frame_bytes: bytes | None = None,
        text_content: str = "",
        window_id: str | None = None,
        timestamp: float | None = None,
    ) -> bool:
        """Publish a video frame only when active, not from own window, and visually changed."""
        if self._video_status != "active":
            return False

        target_window = window_id or self._video_source.id
        if target_window in self._excluded_windows or self._video_source.is_own_window:
            return False

        digest_source = (frame_bytes or b"") + text_content.encode("utf-8")
        frame_hash = hashlib.sha256(digest_source).hexdigest()
        if frame_hash == self._last_frame_hash:
            return False

        self._last_frame_hash = frame_hash
        await self._bus.publish(
            Channels.MEDIA_FRAME,
            {
                "source_id": target_window,
                "source_kind": self._video_source.kind,
                "frame_hash": frame_hash,
                "text": text_content,
                "size_bytes": len(frame_bytes) if frame_bytes else 0,
                "timestamp": timestamp if timestamp is not None else time.time(),
            },
        )
        return True

    async def _capture_loop(self) -> None:
        while True:
            if self._audio_backend is not None and self._audio_status == "active":
                chunk = await self._audio_backend.read_chunk(self._audio_source)
                if chunk:
                    await self.push_audio_chunk(chunk)
            if self._video_backend is not None and self._video_status == "active":
                frame = await self._video_backend.read_frame(self._video_source)
                if frame:
                    await self.push_video_frame(
                        frame_bytes=frame.get("bytes"),
                        text_content=frame.get("text", ""),
                        window_id=frame.get("window_id"),
                    )
            await asyncio.sleep(self._poll_interval_s)
