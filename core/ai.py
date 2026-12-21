"""AI reasoning core and an OpenAI-compatible chat completions provider."""

from __future__ import annotations

import asyncio
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from typing import Any, Protocol

from core.bus import BusEvent, MainBus
from core.channels import Channels


class AIProviderError(RuntimeError):
    """Raised when an AI provider cannot return a usable response."""


@dataclass(frozen=True, slots=True)
class AIResponse:
    text: str
    prompt_tokens: int = 0
    completion_tokens: int = 0


class AIProvider(Protocol):
    model: str

    async def generate(self, context: dict[str, Any]) -> AIResponse: ...


class ChatCompletionsProvider:
    """Calls an OpenAI-compatible chat completions endpoint."""

    def __init__(
        self,
        api_url: str,
        api_key: str | None,
        model: str,
        timeout: float = 30,
    ) -> None:
        self.api_url = api_url
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    @classmethod
    def from_environment(cls) -> ChatCompletionsProvider:
        return cls(
            api_url=os.getenv(
                "AI_API_URL",
                "https://api.openai.com/v1/chat/completions",
            ),
            api_key=os.getenv("AI_API_KEY"),
            model=os.getenv("AI_MODEL", "gpt-4o-mini"),
        )

    async def generate(self, context: dict[str, Any]) -> AIResponse:
        if not self.api_key:
            raise AIProviderError("AI_API_KEY is not configured")

        request_body = json.dumps(
            {
                "model": self.model,
                "messages": [
                    {
                        "role": "system",
                        "content": (
                            "Ты помощник для подготовки ответа на собеседовании. "
                            "Дай краткую практическую подсказку на русском языке, "
                            "опирайся только на предоставленный контекст и явно "
                            "обозначай неопределённость. Не выдумывай факты о кандидате."
                        ),
                    },
                    {
                        "role": "user",
                        "content": "Проанализируй контекст и предложи подсказку:\n"
                        + json.dumps(context, ensure_ascii=False),
                    },
                ],
            },
            ensure_ascii=False,
        ).encode("utf-8")
        request = urllib.request.Request(
            self.api_url,
            data=request_body,
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            response_body = await asyncio.to_thread(self._send_request, request)
        except AIProviderError:
            raise
        except urllib.error.HTTPError as exc:
            raise AIProviderError(
                f"AI provider returned HTTP {exc.code}"
            ) from exc
        except urllib.error.URLError as exc:
            raise AIProviderError("Could not connect to AI provider") from exc
        except TimeoutError as exc:
            raise AIProviderError("AI provider request timed out") from exc
        except UnicodeDecodeError as exc:
            raise AIProviderError("AI provider returned an invalid response") from exc
        except ValueError as exc:
            raise AIProviderError("AI provider URL is invalid") from exc

        try:
            result = json.loads(response_body)
            text = result["choices"][0]["message"]["content"]
            usage = result.get("usage") or {}
            if not isinstance(text, str) or not text.strip():
                raise ValueError("empty response")
            return AIResponse(
                text=text.strip(),
                prompt_tokens=self._token_count(usage.get("prompt_tokens")),
                completion_tokens=self._token_count(usage.get("completion_tokens")),
            )
        except (json.JSONDecodeError, KeyError, IndexError, TypeError, ValueError) as exc:
            raise AIProviderError("AI provider returned an invalid response") from exc

    def _send_request(self, request: urllib.request.Request) -> str:
        with urllib.request.urlopen(request, timeout=self.timeout) as response:
            return response.read().decode("utf-8")

    @staticmethod
    def _token_count(value: Any) -> int:
        return value if isinstance(value, int) and value >= 0 else 0


class AICore:
    """Runs AI analysis from bus context and reports results through the bus."""

    def __init__(self, bus: MainBus, provider: AIProvider) -> None:
        self._bus = bus
        self._provider = provider
        self._context: dict[str, Any] | None = None
        self._active_task: asyncio.Task[None] | None = None
        self._request_id = 0
        self._tokens_session = 0
        self._unsubscribers = [
            bus.subscribe(Channels.CONTEXT_UPDATED, self._on_context_updated),
            bus.subscribe(Channels.AGENT_CONTROL, self._on_agent_control),
        ]

    async def close(self) -> None:
        active_task = self._active_task
        self._cancel_active()
        if active_task is not None:
            await asyncio.gather(active_task, return_exceptions=True)
        for unsubscribe in self._unsubscribers:
            unsubscribe()
        self._unsubscribers.clear()

    async def _on_context_updated(self, event: BusEvent) -> None:
        self._context = event.payload
        state = self._bus.get_state(Channels.AGENT_STATE) or {}
        if state.get("status") == "listening" and state.get("mode") == "auto":
            await self._start_generation(self._context)

    async def _on_agent_control(self, event: BusEvent) -> None:
        action = event.payload.get("action")
        if action in ("pause", "reset"):
            self._cancel_active()
        elif action == "start":
            state = self._bus.get_state(Channels.AGENT_STATE) or {}
            if (
                state.get("status") == "listening"
                and state.get("mode") == "auto"
                and self._context is not None
            ):
                await self._start_generation(self._context)
        elif action == "analyze":
            state = self._bus.get_state(Channels.AGENT_STATE) or {}
            if state.get("status") != "listening":
                return
            if self._context is None:
                await self._bus.publish(
                    Channels.AI_HINT_UPDATE,
                    {"status": "warning", "text": "Пока нет контекста для анализа."},
                )
                return
            await self._start_generation(self._context)

    async def _start_generation(self, context: dict[str, Any]) -> None:
        self._cancel_active()
        self._request_id += 1
        request_id = self._request_id
        state = self._bus.get_state(Channels.AGENT_STATE) or {
            "status": "listening",
            "mode": "manual",
        }
        state["status"] = "generating"
        await self._bus.publish(Channels.AGENT_STATE, state)
        self._active_task = asyncio.create_task(
            self._generate(request_id, dict(context), state)
        )

    async def _generate(
        self,
        request_id: int,
        context: dict[str, Any],
        previous_state: dict[str, Any],
    ) -> None:
        started_at = time.monotonic()
        try:
            result: AIResponse = await self._provider.generate(context)
            if request_id != self._request_id:
                return

            elapsed_ms = round((time.monotonic() - started_at) * 1000)
            tokens_step = result.prompt_tokens + result.completion_tokens
            self._tokens_session += tokens_step
            await self._bus.publish(
                Channels.AI_HINT_UPDATE,
                {"status": "ready", "text": result.text, "model": self._provider.model},
            )
            await self._bus.publish(
                Channels.TELEMETRY_METRICS,
                {
                    "connected": True,
                    "latency_ms": elapsed_ms,
                    "tokens_step": tokens_step,
                    "tokens_session": self._tokens_session,
                    "tokens_remaining": None,
                },
            )
            previous_state["status"] = "listening"
            previous_state.pop("error", None)
            await self._bus.publish(Channels.AGENT_STATE, previous_state)
        except asyncio.CancelledError:
            return
        except AIProviderError as exc:
            if request_id != self._request_id:
                return
            elapsed_ms = round((time.monotonic() - started_at) * 1000)
            await self._bus.publish(
                Channels.AI_HINT_UPDATE,
                {"status": "error", "text": f"Не удалось получить подсказку: {exc}"},
            )
            current_metrics = self._bus.get_state(Channels.TELEMETRY_METRICS) or {}
            current_metrics.update(
                {
                    "connected": False,
                    "latency_ms": elapsed_ms,
                    "tokens_step": 0,
                    "tokens_session": self._tokens_session,
                }
            )
            await self._bus.publish(Channels.TELEMETRY_METRICS, current_metrics)
            previous_state["status"] = "error"
            previous_state["error"] = str(exc)
            await self._bus.publish(Channels.AGENT_STATE, previous_state)
        finally:
            if request_id == self._request_id:
                self._active_task = None

    def _cancel_active(self) -> None:
        if self._active_task is not None and not self._active_task.done():
            self._active_task.cancel()
        self._active_task = None
