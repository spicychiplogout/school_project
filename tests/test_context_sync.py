import unittest

from core.bus import BusEvent, MainBus
from core.channels import Channels
from core.modules.context_sync import ContextSyncEngine


class ContextSyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_correlates_speech_with_screen_at_same_timestamp(self) -> None:
        bus = MainBus()
        engine = ContextSyncEngine(bus)
        engine.set_profile(
            {
                "role": "Backend Python Developer",
                "skills": ["Python", "asyncio", "SQL"],
                "projects": ["Interview AI Assistant"],
            }
        )
        engine.start()

        contexts: list[BusEvent] = []
        bus.subscribe(Channels.CONTEXT_UPDATED, contexts.append)

        await bus.publish(
            Channels.MEDIA_FRAME,
            {"text": "x = [1, 2, 3]\nprint(x[5])", "source_id": "ide", "timestamp": 100.0},
        )
        await bus.publish(
            Channels.MEDIA_FRAME,
            {"text": "unrelated next slide", "source_id": "ide", "timestamp": 120.0},
        )
        # Speech occurred at t=105.0, so it must match the t=100.0 frame
        await bus.publish(
            Channels.STT_TRANSCRIPT_UPDATE,
            {"text": "What error happens on this line?", "intelligible": True, "timestamp": 105.0},
        )

        last_ctx = contexts[-1].payload
        self.assertEqual(last_ctx["trigger"], "speech")
        self.assertEqual(last_ctx["screen"]["text"], "x = [1, 2, 3]\nprint(x[5])")
        self.assertEqual(last_ctx["profile"]["role"], "Backend Python Developer")
        self.assertEqual(len(last_ctx["dialogue_history"]), 1)
        engine.stop()

    async def test_maintains_short_term_dialogue_history(self) -> None:
        bus = MainBus()
        engine = ContextSyncEngine(bus, max_dialogue_turns=2)
        engine.start()

        for i, q in enumerate(["Q1", "Q2", "Q3"]):
            await bus.publish(
                Channels.STT_TRANSCRIPT_UPDATE,
                {"text": q, "intelligible": True, "timestamp": float(10 + i)},
            )

        ctx = bus.get_state(Channels.CONTEXT_UPDATED)
        self.assertIsNotNone(ctx)
        self.assertEqual([t["text"] for t in ctx["dialogue_history"]], ["Q2", "Q3"])
        engine.stop()


if __name__ == "__main__":
    unittest.main()
