"""Main Event & State Bus for decoupled communication across core and UI."""

from __future__ import annotations

import asyncio
import inspect
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Callable

EventHandler = Callable[["BusEvent"], Any]


@dataclass(frozen=True, slots=True)
class BusEvent:
    channel: str
    payload: dict[str, Any]
    timestamp: float = field(default_factory=time.time)

    def to_dict(self) -> dict[str, Any]:
        return {
            "channel": self.channel,
            "payload": self.payload,
            "timestamp": self.timestamp,
        }


class MainBus:
    """In-process async event and state bus acting as the single source of truth."""

    def __init__(self) -> None:
        self._subscribers: dict[str, list[EventHandler]] = defaultdict(list)
        self._state: dict[str, dict[str, Any]] = {}

    def subscribe(self, channel: str, handler: EventHandler) -> Callable[[], None]:
        """Subscribe to a specific channel or '*' for all channels. Returns unsubscribe fn."""
        handlers = self._subscribers[channel]
        if handler not in handlers:
            handlers.append(handler)

        def unsubscribe() -> None:
            if handler in self._subscribers[channel]:
                self._subscribers[channel].remove(handler)

        return unsubscribe

    def get_state(self, channel: str) -> dict[str, Any] | None:
        state = self._state.get(channel)
        return dict(state) if state is not None else None

    def get_snapshot(self) -> dict[str, dict[str, Any]]:
        return {ch: dict(payload) for ch, payload in self._state.items()}

    async def publish(self, channel: str, payload: dict[str, Any]) -> BusEvent:
        event = BusEvent(channel=channel, payload=dict(payload))
        self._state[channel] = dict(payload)

        targets = list(self._subscribers.get(channel, ())) + list(
            self._subscribers.get("*", ())
        )
        for handler in targets:
            result = handler(event)
            if inspect.isawaitable(result):
                await result

        return event

    def publish_nowait(self, channel: str, payload: dict[str, Any]) -> asyncio.Task[BusEvent]:
        return asyncio.create_task(self.publish(channel, payload))
