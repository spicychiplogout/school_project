import asyncio
import unittest

from core.bus import MainBus
from core.channels import Channels
from core.main import create_runtime, seed_initial_state


class CoreIntegrationTests(unittest.IsolatedAsyncioTestCase):
    async def test_full_pipeline_from_media_to_hint_telemetry_and_history(self) -> None:
        bus = MainBus()
        await seed_initial_state(bus)
        runtime = create_runtime(bus)

        await runtime.storage.save_profile(
            {
                "role": "Python Developer",
                "skills": ["Python", "asyncio"],
                "projects": ["Realtime Interview Assistant"],
            }
        )
        await runtime.storage.set_history_enabled(True)

        await bus.publish(Channels.AGENT_CONTROL, {"action": "set_mode", "mode": "auto"})
        await bus.publish(Channels.AGENT_CONTROL, {"action": "start"})
        await runtime.media.start_audio()
        await runtime.media.start_video()

        await runtime.media.push_video_frame(text_content="def solve(nums): pass", timestamp=10.0)
        await runtime.media.push_audio_chunk(b"Explain this code and its complexity", timestamp=11.0)

        await asyncio.sleep(0.05)

        hint = bus.get_state(Channels.AI_HINT_UPDATE)
        self.assertIsNotNone(hint)
        self.assertEqual(hint["kind"], "solution")

        metrics = bus.get_state(Channels.TELEMETRY_METRICS)
        self.assertGreater(metrics["tokens_session"], 0)
        self.assertGreater(metrics["latency_ms"], 0)

        history = runtime.storage.get_history()
        self.assertEqual(len(history["items"]), 2)
        await runtime.stop()


if __name__ == "__main__":
    unittest.main()
