"""Profile & Storage module: candidate profile persistence and optional session history."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable

from core.bus import BusEvent, MainBus
from core.channels import Channels


class ProfileStorageModule:
    """Manages candidate profile and optional Q&A / review-topic history (never raw media)."""

    def __init__(
        self,
        bus: MainBus,
        storage_dir: str | Path | None = None,
        history_enabled: bool = False,
    ) -> None:
        self._bus = bus
        self._storage_dir = Path(storage_dir) if storage_dir is not None else None
        self._history_enabled = history_enabled
        self._profile: dict[str, Any] = {
            "role": "",
            "skills": [],
            "projects": [],
        }
        self._history: list[dict[str, Any]] = []
        self._review_topics: list[str] = []
        self._unsubscribers: list[Callable[[], None]] = []
        self._publishing = False

        if self._storage_dir is not None:
            self._load_from_disk()

    @property
    def history_enabled(self) -> bool:
        return self._history_enabled

    def start(self) -> None:
        if not self._unsubscribers:
            self._unsubscribers = [
                self._bus.subscribe(Channels.STT_TRANSCRIPT_UPDATE, self._on_transcript),
                self._bus.subscribe(Channels.AI_HINT_UPDATE, self._on_hint_update),
                self._bus.subscribe(Channels.STORAGE_HISTORY_EVENT, self._on_storage_command),
            ]

    def stop(self) -> None:
        for unsub in self._unsubscribers:
            unsub()
        self._unsubscribers.clear()

    async def save_profile(self, profile: dict[str, Any]) -> dict[str, Any]:
        self._profile = {
            "role": str(profile.get("role", "")),
            "skills": [str(s) for s in profile.get("skills", [])],
            "projects": [str(p) for p in profile.get("projects", [])],
        }
        self._persist_to_disk()
        await self._emit_storage_event({"type": "profile_updated", "profile": dict(self._profile)})
        return dict(self._profile)

    def get_profile(self) -> dict[str, Any]:
        return dict(self._profile)

    async def set_history_enabled(self, enabled: bool) -> None:
        self._history_enabled = bool(enabled)
        self._persist_to_disk()
        await self._emit_storage_event(
            {"type": "history_setting_changed", "history_enabled": self._history_enabled}
        )

    async def mark_topic_for_review(self, topic: str) -> None:
        clean = topic.strip()
        if clean and clean not in self._review_topics:
            self._review_topics.append(clean)
            self._persist_to_disk()
        await self._emit_storage_event(
            {"type": "review_topics_updated", "review_topics": list(self._review_topics)}
        )

    def get_history(self) -> dict[str, Any]:
        return {
            "history_enabled": self._history_enabled,
            "items": list(self._history),
            "review_topics": list(self._review_topics),
        }

    async def _on_transcript(self, event: BusEvent) -> None:
        if not self._history_enabled:
            return
        text = str(event.payload.get("text", "")).strip()
        if not text:
            return
        entry = {
            "entry_type": "question",
            "text": text,
            "intelligible": bool(event.payload.get("intelligible", True)),
            "timestamp": float(event.payload.get("timestamp", time.time())),
        }
        self._history.append(entry)
        self._persist_to_disk()

    async def _on_hint_update(self, event: BusEvent) -> None:
        if not self._history_enabled:
            return
        entry = {
            "entry_type": "hint",
            "kind": event.payload.get("kind", "plan"),
            "text": str(event.payload.get("text", "")),
            "points": list(event.payload.get("points", [])),
            "timestamp": float(event.payload.get("timestamp", time.time())),
        }
        self._history.append(entry)
        self._persist_to_disk()

    async def _on_storage_command(self, event: BusEvent) -> None:
        if self._publishing:
            return
        action = event.payload.get("action")
        if action == "save_profile" and isinstance(event.payload.get("profile"), dict):
            await self.save_profile(event.payload["profile"])
        elif action == "set_history_enabled":
            await self.set_history_enabled(bool(event.payload.get("enabled", False)))
        elif action == "mark_topic":
            await self.mark_topic_for_review(str(event.payload.get("topic", "")))
        elif action == "get_history":
            await self._emit_storage_event({"type": "history_loaded", **self.get_history()})

    async def _emit_storage_event(self, payload: dict[str, Any]) -> None:
        self._publishing = True
        try:
            await self._bus.publish(Channels.STORAGE_HISTORY_EVENT, payload)
        finally:
            self._publishing = False

    def _load_from_disk(self) -> None:
        if self._storage_dir is None:
            return
        profile_path = self._storage_dir / "profile.json"
        if profile_path.exists():
            data = json.loads(profile_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self._profile = {
                    "role": str(data.get("role", "")),
                    "skills": list(data.get("skills", [])),
                    "projects": list(data.get("projects", [])),
                }
        history_path = self._storage_dir / "history.json"
        if history_path.exists():
            data = json.loads(history_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                self._history = list(data.get("items", []))
                self._review_topics = list(data.get("review_topics", []))

    def _persist_to_disk(self) -> None:
        if self._storage_dir is None:
            return
        self._storage_dir.mkdir(parents=True, exist_ok=True)
        (self._storage_dir / "profile.json").write_text(
            json.dumps(self._profile, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        if self._history_enabled or self._review_topics:
            (self._storage_dir / "history.json").write_text(
                json.dumps(
                    {"items": self._history, "review_topics": self._review_topics},
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
