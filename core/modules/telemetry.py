"""Telemetry & Quota Tracker: connection health, latency, token usage, and quota."""

from __future__ import annotations

from typing import Any, Callable

from core.bus import BusEvent, MainBus
from core.channels import Channels


class TelemetryTracker:
    """Tracks model/STT connectivity, latency, and token consumption via MainBus."""

    def __init__(
        self,
        bus: MainBus,
        token_quota: int | None = 100_000,
    ) -> None:
        self._bus = bus
        self._token_quota = token_quota
        self._model_connected = True
        self._stt_connected = True
        self._latency_ms = 0
        self._tokens_step = 0
        self._tokens_input_session = 0
        self._tokens_output_session = 0
        self._tokens_session = 0
        self._warning: str | None = None
        self._unsubscribe: Callable[[], None] | None = None

    def start(self) -> None:
        if self._unsubscribe is None:
            self._unsubscribe = self._bus.subscribe(
                Channels.AI_HINT_UPDATE, self._on_hint_update
            )

    def stop(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None

    async def set_connection(
        self,
        *,
        model_connected: bool | None = None,
        stt_connected: bool | None = None,
        reason: str | None = None,
    ) -> None:
        if model_connected is not None:
            self._model_connected = model_connected
        if stt_connected is not None:
            self._stt_connected = stt_connected

        connected = self._model_connected and self._stt_connected
        if not connected:
            self._warning = (
                reason
                or "Потеряно соединение с ИИ-моделью или STT. Анализ приостановлен."
            )
            await self._publish_metrics()
            await self._bus.publish(Channels.AGENT_CONTROL, {"action": "pause"})
        else:
            self._warning = None
            await self._publish_metrics()

    async def _on_hint_update(self, event: BusEvent) -> None:
        payload = event.payload
        usage = payload.get("usage") or {}
        in_tok = int(usage.get("input_tokens", 0))
        out_tok = int(usage.get("output_tokens", 0))
        step_tok = int(usage.get("total_tokens", in_tok + out_tok))

        self._tokens_step = step_tok
        self._tokens_input_session += in_tok
        self._tokens_output_session += out_tok
        self._tokens_session += step_tok
        if "latency_ms" in payload:
            self._latency_ms = int(payload["latency_ms"])

        await self._publish_metrics()

    async def _publish_metrics(self) -> None:
        remaining = (
            max(0, self._token_quota - self._tokens_session)
            if self._token_quota is not None
            else None
        )
        await self._bus.publish(
            Channels.TELEMETRY_METRICS,
            {
                "connected": self._model_connected and self._stt_connected,
                "model_connected": self._model_connected,
                "stt_connected": self._stt_connected,
                "latency_ms": self._latency_ms,
                "tokens_step": self._tokens_step,
                "tokens_input_session": self._tokens_input_session,
                "tokens_output_session": self._tokens_output_session,
                "tokens_session": self._tokens_session,
                "tokens_remaining": remaining,
                "warning": self._warning,
            },
        )
