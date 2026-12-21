"""Entrypoint for the Python core process communicating with Electron."""

from __future__ import annotations

import asyncio

from core.ai import AICore, ChatCompletionsProvider
from core.bridge import StdioBridge
from core.bus import BusEvent, MainBus
from core.channels import Channels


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
    register_basic_handlers(bus)
    ai_core = AICore(bus, ChatCompletionsProvider.from_environment())
    bridge = StdioBridge(bus)
    try:
        await bridge.run_stream()
    finally:
        await ai_core.close()


def main() -> None:
    try:
        asyncio.run(run_core())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
