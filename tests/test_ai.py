import asyncio
import json
import unittest
from unittest.mock import patch

from core.ai import AIResponse, AICore, AIProviderError, ChatCompletionsProvider
from core.bus import MainBus
from core.channels import Channels
from core.main import register_basic_handlers, seed_initial_state


class FakeProvider:
    model = "test-model"

    def __init__(self, response=None, error=None):
        self.response = response or AIResponse("Подсказка", 12, 4)
        self.error = error
        self.contexts = []

    async def generate(self, context):
        self.contexts.append(context)
        if self.error:
            raise self.error
        return self.response


class ChatCompletionsProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_sends_configured_request_and_parses_usage(self):
        class FakeHTTPResponse:
            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return None

            def read(self):
                return json.dumps(
                    {
                        "choices": [{"message": {"content": " Ответ "}}],
                        "usage": {"prompt_tokens": 9, "completion_tokens": 3},
                    }
                ).encode()

        provider = ChatCompletionsProvider(
            "https://provider.test/v1/chat/completions",
            "test-key",
            "test-model",
        )
        with patch("core.ai.urllib.request.urlopen", return_value=FakeHTTPResponse()) as urlopen:
            response = await provider.generate({"question": "Как решить?"})

        request = urlopen.call_args.args[0]
        self.assertEqual(request.full_url, "https://provider.test/v1/chat/completions")
        self.assertEqual(request.get_header("Authorization"), "Bearer test-key")
        self.assertEqual(response, AIResponse("Ответ", 9, 3))

    async def test_requires_api_key(self):
        provider = ChatCompletionsProvider("https://provider.test", None, "test-model")
        with self.assertRaisesRegex(AIProviderError, "AI_API_KEY"):
            await provider.generate({"question": "test"})


class AICoreTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.bus = MainBus()
        await seed_initial_state(self.bus)
        register_basic_handlers(self.bus)

    async def asyncTearDown(self):
        if hasattr(self, "ai_core"):
            await self.ai_core.close()

    async def test_auto_mode_generates_hints_and_updates_metrics(self):
        provider = FakeProvider()
        self.ai_core = AICore(self.bus, provider)
        await self.bus.publish(
            Channels.AGENT_CONTROL, {"action": "set_mode", "mode": "auto"}
        )
        await self.bus.publish(Channels.AGENT_CONTROL, {"action": "start"})
        context = {"question": "Расскажите о проекте"}
        await self.bus.publish(Channels.CONTEXT_UPDATED, context)
        await self.ai_core._active_task

        self.assertEqual(provider.contexts, [context])
        self.assertEqual(
            self.bus.get_state(Channels.AI_HINT_UPDATE),
            {"status": "ready", "text": "Подсказка", "model": "test-model"},
        )
        self.assertEqual(self.bus.get_state(Channels.TELEMETRY_METRICS)["tokens_step"], 16)
        self.assertEqual(self.bus.get_state(Channels.AGENT_STATE)["status"], "listening")

    async def test_manual_mode_generates_only_after_analyze_command(self):
        provider = FakeProvider()
        self.ai_core = AICore(self.bus, provider)
        await self.bus.publish(Channels.AGENT_CONTROL, {"action": "start"})
        await self.bus.publish(Channels.CONTEXT_UPDATED, {"question": "Первый"})
        self.assertEqual(provider.contexts, [])

        await self.bus.publish(Channels.AGENT_CONTROL, {"action": "analyze"})
        await self.ai_core._active_task
        self.assertEqual(provider.contexts, [{"question": "Первый"}])

    async def test_provider_failure_is_reported_to_bus(self):
        provider = FakeProvider(error=AIProviderError("provider unavailable"))
        self.ai_core = AICore(self.bus, provider)
        await self.bus.publish(Channels.AGENT_CONTROL, {"action": "start"})
        await self.bus.publish(Channels.CONTEXT_UPDATED, {"question": "Вопрос"})
        await self.bus.publish(Channels.AGENT_CONTROL, {"action": "analyze"})
        await self.ai_core._active_task

        self.assertEqual(self.bus.get_state(Channels.AGENT_STATE)["status"], "error")
        self.assertEqual(self.bus.get_state(Channels.TELEMETRY_METRICS)["connected"], False)
        self.assertEqual(self.bus.get_state(Channels.AI_HINT_UPDATE)["status"], "error")

    async def test_pause_cancels_active_request(self):
        started = asyncio.Event()

        class SlowProvider(FakeProvider):
            async def generate(self, context):
                started.set()
                await asyncio.Future()

        self.ai_core = AICore(self.bus, SlowProvider())
        await self.bus.publish(
            Channels.AGENT_CONTROL, {"action": "set_mode", "mode": "auto"}
        )
        await self.bus.publish(Channels.AGENT_CONTROL, {"action": "start"})
        await self.bus.publish(Channels.CONTEXT_UPDATED, {"question": "Вопрос"})
        await started.wait()
        await self.bus.publish(Channels.AGENT_CONTROL, {"action": "pause"})
        await asyncio.sleep(0)

        self.assertEqual(self.bus.get_state(Channels.AGENT_STATE)["status"], "paused")
        self.assertIsNone(self.bus.get_state(Channels.AI_HINT_UPDATE))


if __name__ == "__main__":
    unittest.main()
