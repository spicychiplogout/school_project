import asyncio
import unittest

from core.bus import BusEvent, MainBus
from core.channels import Channels
from core.modules.agent_controller import AgentLoopController


class AgentControllerTests(unittest.IsolatedAsyncioTestCase):
    async def test_auto_mode_runs_step_on_context_update(self) -> None:
        bus = MainBus()
        seen_contexts: list[dict] = []

        async def fake_analyze(ctx: dict) -> dict:
            seen_contexts.append(ctx)
            return {"text": "Use a hash map for O(n) lookup."}

        controller = AgentLoopController(bus, analyze_fn=fake_analyze)
        controller.start()

        hints: list[BusEvent] = []
        bus.subscribe(Channels.AI_HINT_UPDATE, hints.append)

        await bus.publish(Channels.AGENT_CONTROL, {"action": "set_mode", "mode": "auto"})
        await bus.publish(Channels.AGENT_CONTROL, {"action": "start"})
        await bus.publish(Channels.CONTEXT_UPDATED, {"utterance": {"text": "Two Sum"}})

        await asyncio.sleep(0.05)

        self.assertEqual(len(seen_contexts), 1)
        self.assertEqual(len(hints), 1)
        self.assertEqual(hints[0].payload["text"], "Use a hash map for O(n) lookup.")
        self.assertEqual(bus.get_state(Channels.AGENT_STATE)["status"], "listening")
        await controller.stop()

    async def test_manual_mode_waits_for_run_step_and_supports_cancellation(self) -> None:
        bus = MainBus()
        cancelled = False

        async def slow_analyze(ctx: dict) -> dict:
            nonlocal cancelled
            try:
                await asyncio.sleep(1.0)
                return {"text": "late"}
            except asyncio.CancelledError:
                cancelled = True
                raise

        controller = AgentLoopController(bus, analyze_fn=slow_analyze)
        controller.start()

        await bus.publish(Channels.AGENT_CONTROL, {"action": "start"})
        await bus.publish(Channels.CONTEXT_UPDATED, {"utterance": {"text": "Question 1"}})
        await asyncio.sleep(0.02)

        # In manual mode, context update alone should NOT trigger analysis
        self.assertEqual(bus.get_state(Channels.AGENT_STATE)["status"], "listening")

        # Trigger step manually, then cancel via reset
        await bus.publish(Channels.AGENT_CONTROL, {"action": "run_step"})
        await asyncio.sleep(0.02)
        self.assertEqual(bus.get_state(Channels.AGENT_STATE)["status"], "thinking")

        await bus.publish(Channels.AGENT_CONTROL, {"action": "reset"})
        self.assertTrue(cancelled)
        self.assertEqual(bus.get_state(Channels.AGENT_STATE)["status"], "idle")
        await controller.stop()


if __name__ == "__main__":
    unittest.main()
