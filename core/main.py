"""Entrypoint for the Python core process communicating with Electron."""

from __future__ import annotations

import asyncio

from dataclasses import dataclass
from pathlib import Path

from core.bridge import StdioBridge
from core.bus import BusEvent, MainBus
from core.channels import Channels
from core.modules.agent_controller import AgentLoopController
from core.modules.ai_core import AICore
from core.modules.context_sync import ContextSyncEngine
from core.modules.media_capture import MediaCaptureModule
from core.modules.storage import ProfileStorageModule
from core.modules.stt import STTModule
from core.modules.telemetry import TelemetryTracker


@dataclass(slots=True)
class CoreRuntime:
    bus: MainBus
    media: MediaCaptureModule
    stt: STTModule
    context: ContextSyncEngine
    ai: AICore
    agent: AgentLoopController
    telemetry: TelemetryTracker
    storage: ProfileStorageModule

    def start(self) -> None:
        self.media.start()
        self.stt.start()
        self.context.start()
        self.agent.start()
        self.telemetry.start()
        self.storage.start()

    async def stop(self) -> None:
        await self.agent.stop()
        await self.media.stop()
        self.stt.stop()
        self.context.stop()
        self.telemetry.stop()
        self.storage.stop()


def create_runtime(
    bus: MainBus,
    storage_dir: str | Path | None = None,
) -> CoreRuntime:
    ai = AICore()
    runtime = CoreRuntime(
        bus=bus,
        media=MediaCaptureModule(bus),
        stt=STTModule(bus),
        context=ContextSyncEngine(bus),
        ai=ai,
        agent=AgentLoopController(bus, analyze_fn=ai.analyze),
        telemetry=TelemetryTracker(bus),
        storage=ProfileStorageModule(bus, storage_dir=storage_dir),
    )
    runtime.start()
    return runtime


async def seed_initial_state(bus: MainBus) -> None:
    await bus.publish(
        Channels.MEDIA_STATUS,
        {"audio": "stopped", "video": "stopped"},
    )
    await bus.publish(
        Channels.AGENT_STATE,
        {"status": "idle", "mode": "manual"},
    )
    await bus.publish(
        Channels.TELEMETRY_METRICS,
        {
            "connected": False,
            "latency_ms": 0,
            "tokens_step": 0,
            "tokens_session": 0,
            "tokens_remaining": None,
        },
    )


def register_basic_handlers(bus: MainBus) -> None:
    async def on_agent_control(event: BusEvent) -> None:
        action = event.payload.get("action")
        current = bus.get_state(Channels.AGENT_STATE) or {"status": "idle", "mode": "manual"}

        if action == "start":
            current["status"] = "listening"
        elif action == "pause":
            current["status"] = "paused"
        elif action == "reset":
            current["status"] = "idle"
        elif action == "set_mode":
            mode = event.payload.get("mode")
            if mode in ("auto", "manual"):
                current["mode"] = mode

        await bus.publish(Channels.AGENT_STATE, current)

    bus.subscribe(Channels.AGENT_CONTROL, on_agent_control)


async def run_core() -> None:
    bus = MainBus()
    await seed_initial_state(bus)
    runtime = create_runtime(bus)
    bridge = StdioBridge(bus)
    try:
        await bridge.run_stream()
    finally:
        await runtime.stop()


def main() -> None:
    try:
        asyncio.run(run_core())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
