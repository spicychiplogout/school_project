"""JSON-Lines stdio IPC bridge between the Python MainBus and Electron."""

from __future__ import annotations

import asyncio
import json
import sys
from typing import Any, Callable, TextIO

from core.bus import BusEvent, MainBus


class StdioBridge:
    """Forwards bus events to stdout and processes JSON-Lines commands from stdin."""

    def __init__(
        self,
        bus: MainBus,
        writer: Callable[[str], None] | None = None,
    ) -> None:
        self._bus = bus
        self._writer = writer or self._default_write
        self._unsubscribe: Callable[[], None] | None = None

    @staticmethod
    def _default_write(line: str) -> None:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()

    def start(self) -> None:
        if self._unsubscribe is None:
            self._unsubscribe = self._bus.subscribe("*", self._on_bus_event)

    def stop(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None

    def _send(self, message: dict[str, Any]) -> None:
        self._writer(json.dumps(message, ensure_ascii=False))

    def _on_bus_event(self, event: BusEvent) -> None:
        self._send(
            {
                "type": "event",
                "channel": event.channel,
                "payload": event.payload,
                "timestamp": event.timestamp,
            }
        )

    async def handle_line(self, raw_line: str) -> None:
        line = raw_line.strip()
        if not line:
            return

        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            self._send({"type": "error", "error": f"Invalid JSON: {exc}"})
            return

        msg_type = msg.get("type")

        if msg_type == "publish":
            channel = msg.get("channel")
            payload = msg.get("payload")
            if not isinstance(channel, str) or not isinstance(payload, dict):
                self._send(
                    {
                        "type": "error",
                        "error": "publish requires string 'channel' and object 'payload'",
                    }
                )
                return
            await self._bus.publish(channel, payload)
        elif msg_type == "get_snapshot":
            self._send({"type": "snapshot", "state": self._bus.get_snapshot()})
        elif msg_type == "ping":
            self._send({"type": "pong"})
        else:
            self._send({"type": "error", "error": f"Unknown message type: {msg_type}"})

    async def run_stream(self, stream: TextIO | None = None) -> None:
        input_stream = stream or sys.stdin
        self.start()
        self._send({"type": "ready", "state": self._bus.get_snapshot()})
        try:
            while True:
                line = await asyncio.to_thread(input_stream.readline)
                if not line:
                    break
                await self.handle_line(line)
        finally:
            self.stop()
