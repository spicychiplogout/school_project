"""Agent Loop Controller: orchestrates analysis steps, modes, pause, and cancellation."""

from __future__ import annotations

import asyncio
import uuid
from typing import Any, Awaitable, Callable

from core.bus import BusEvent, MainBus
from core.channels import Channels

AnalyzeFn = Callable[[dict[str, Any]], Awaitable[dict[str, Any] | None]]


class AgentLoopController:
    """Manages the AI agent loop lifecycle via agent.control and context.updated."""

    def __init__(
        self,
        bus: MainBus,
        analyze_fn: AnalyzeFn | None = None,
    ) -> None:
        self._bus = bus
        self._analyze_fn = analyze_fn
        self._status = "idle"
        self._mode = "manual"
        self._active_task: asyncio.Task[None] | None = None
        self._current_step_id: str | None = None
        self._unsubscribers: list[Callable[[], None]] = []

    def set_analyze_fn(self, analyze_fn: AnalyzeFn) -> None:
        self._analyze_fn = analyze_fn

    def start(self) -> None:
        if not self._unsubscribers:
            self._unsubscribers = [
                self._bus.subscribe(Channels.AGENT_CONTROL, self._on_agent_control),
                self._bus.subscribe(Channels.CONTEXT_UPDATED, self._on_context_updated),
            ]

    async def stop(self) -> None:
        await self._cancel_active_step()
        for unsub in self._unsubscribers:
            unsub()
        self._unsubscribers.clear()

    async def _publish_state(self, status: str | None = None) -> None:
        if status is not None:
            self._status = status
        await self._bus.publish(
            Channels.AGENT_STATE,
            {
                "status": self._status,
                "mode": self._mode,
                "step_id": self._current_step_id,
            },
        )

    async def _cancel_active_step(self) -> bool:
        if self._active_task is not None and not self._active_task.done():
            self._active_task.cancel()
            try:
                await self._active_task
            except asyncio.CancelledError:
                pass
            self._active_task = None
            self._current_step_id = None
            return True
        self._active_task = None
        self._current_step_id = None
        return False

    async def _on_agent_control(self, event: BusEvent) -> None:
        action = event.payload.get("action")

        if action == "start":
            await self._publish_state("listening")
        elif action == "pause":
            await self._cancel_active_step()
            await self._publish_state("paused")
        elif action == "reset":
            await self._cancel_active_step()
            await self._publish_state("idle")
        elif action == "cancel":
            await self._cancel_active_step()
            next_status = "listening" if self._status == "thinking" else self._status
            await self._publish_state(next_status)
        elif action == "set_mode":
            mode = event.payload.get("mode")
            if mode in ("auto", "manual"):
                self._mode = mode
                await self._publish_state()
        elif action in ("run_step", "trigger"):
            if self._status in ("paused",):
                return
            context = self._bus.get_state(Channels.CONTEXT_UPDATED)
            if context is not None:
                await self._start_step(context)

    async def _on_context_updated(self, event: BusEvent) -> None:
        if self._mode != "auto" or self._status not in ("listening", "thinking"):
            return
        await self._start_step(event.payload)

    async def _start_step(self, context: dict[str, Any]) -> None:
        if self._analyze_fn is None:
            return
        await self._cancel_active_step()
        step_id = uuid.uuid4().hex[:8]
        self._current_step_id = step_id
        self._active_task = asyncio.create_task(self._run_step(step_id, context))

    async def _run_step(self, step_id: str, context: dict[str, Any]) -> None:
        await self._publish_state("thinking")
        try:
            assert self._analyze_fn is not None
            result = await self._analyze_fn(context)
            if result is not None:
                await self._bus.publish(Channels.AI_HINT_UPDATE, result)
            if self._current_step_id == step_id:
                self._current_step_id = None
                await self._publish_state("listening")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if self._current_step_id == step_id:
                self._current_step_id = None
                await self._bus.publish(
                    Channels.AGENT_STATE,
                    {
                        "status": "error",
                        "mode": self._mode,
                        "step_id": None,
                        "error": str(exc),
                    },
                )
