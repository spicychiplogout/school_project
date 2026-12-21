"""Context & Sync Engine: multimodal alignment, dialogue memory, and profile injection."""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass
from typing import Any, Callable

from core.bus import BusEvent, MainBus
from core.channels import Channels


@dataclass(frozen=True, slots=True)
class ScreenSnapshot:
    timestamp: float
    text: str
    source_id: str = ""
    frame_hash: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "text": self.text,
            "source_id": self.source_id,
            "frame_hash": self.frame_hash,
        }


class ContextSyncEngine:
    """Aligns timestamped speech with screen frames, dialogue history, and candidate profile."""

    def __init__(
        self,
        bus: MainBus,
        max_dialogue_turns: int = 12,
        max_frame_history: int = 30,
        sync_tolerance_s: float = 5.0,
    ) -> None:
        self._bus = bus
        self._dialogue_history: deque[dict[str, Any]] = deque(maxlen=max_dialogue_turns)
        self._frame_history: deque[ScreenSnapshot] = deque(maxlen=max_frame_history)
        self._sync_tolerance_s = sync_tolerance_s
        self._profile: dict[str, Any] = {
            "role": "",
            "skills": [],
            "projects": [],
        }
        self._unsubscribers: list[Callable[[], None]] = []

    def start(self) -> None:
        if not self._unsubscribers:
            self._unsubscribers = [
                self._bus.subscribe(Channels.MEDIA_FRAME, self._on_media_frame),
                self._bus.subscribe(Channels.STT_TRANSCRIPT_UPDATE, self._on_transcript),
                self._bus.subscribe(Channels.STORAGE_HISTORY_EVENT, self._on_storage_event),
            ]

    def stop(self) -> None:
        for unsub in self._unsubscribers:
            unsub()
        self._unsubscribers.clear()

    def set_profile(self, profile: dict[str, Any]) -> None:
        self._profile = {
            "role": profile.get("role", ""),
            "skills": list(profile.get("skills", [])),
            "projects": list(profile.get("projects", [])),
        }

    def clear_history(self) -> None:
        self._dialogue_history.clear()
        self._frame_history.clear()

    def _match_frame(self, speech_ts: float) -> ScreenSnapshot | None:
        if not self._frame_history:
            return None

        # Prefer the latest frame captured at or before the speech timestamp
        candidates = [f for f in self._frame_history if f.timestamp <= speech_ts]
        if candidates:
            return candidates[-1]

        # Otherwise pick the closest frame within sync tolerance
        closest = min(self._frame_history, key=lambda f: abs(f.timestamp - speech_ts))
        if abs(closest.timestamp - speech_ts) <= self._sync_tolerance_s:
            return closest
        return self._frame_history[-1]

    async def _on_storage_event(self, event: BusEvent) -> None:
        if event.payload.get("type") == "profile_updated":
            profile = event.payload.get("profile")
            if isinstance(profile, dict):
                self.set_profile(profile)

    async def _on_media_frame(self, event: BusEvent) -> None:
        payload = event.payload
        snapshot = ScreenSnapshot(
            timestamp=float(payload.get("timestamp", time.time())),
            text=str(payload.get("text", "")),
            source_id=str(payload.get("source_id", "")),
            frame_hash=str(payload.get("frame_hash", "")),
        )
        self._frame_history.append(snapshot)
        await self._publish_context(
            utterance=self._dialogue_history[-1] if self._dialogue_history else None,
            screen=snapshot,
            trigger="screen_change",
        )

    async def _on_transcript(self, event: BusEvent) -> None:
        payload = event.payload
        ts = float(payload.get("timestamp", time.time()))
        turn = {
            "speaker": payload.get("speaker", "interviewer"),
            "text": str(payload.get("text", "")),
            "intelligible": bool(payload.get("intelligible", True)),
            "timestamp": ts,
            "warning": payload.get("warning"),
        }
        if turn["text"].strip():
            self._dialogue_history.append(turn)

        matched_screen = self._match_frame(ts)
        await self._publish_context(
            utterance=turn,
            screen=matched_screen,
            trigger="speech",
        )

    async def _publish_context(
        self,
        utterance: dict[str, Any] | None,
        screen: ScreenSnapshot | None,
        trigger: str,
    ) -> None:
        await self._bus.publish(
            Channels.CONTEXT_UPDATED,
            {
                "trigger": trigger,
                "utterance": utterance,
                "screen": screen.to_dict() if screen is not None else None,
                "dialogue_history": list(self._dialogue_history),
                "profile": dict(self._profile),
                "timestamp": time.time(),
            },
        )
