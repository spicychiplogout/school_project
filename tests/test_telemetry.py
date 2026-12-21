import unittest

from core.bus import BusEvent, MainBus
from core.channels import Channels
from core.modules.telemetry import TelemetryTracker


class TelemetryTrackerTests(unittest.IsolatedAsyncioTestCase):
    async def test_accumulates_tokens_latency_and_remaining_quota(self) -> None:
        bus = MainBus()
        tracker = TelemetryTracker(bus, token_quota=1000)
        tracker.start()

        await bus.publish(
            Channels.AI_HINT_UPDATE,
            {
                "text": "Hint 1",
                "latency_ms": 120,
                "usage": {"input_tokens": 100, "output_tokens": 50, "total_tokens": 150},
            },
        )
        await bus.publish(
            Channels.AI_HINT_UPDATE,
            {
                "text": "Hint 2",
                "latency_ms": 95,
                "usage": {"input_tokens": 200, "output_tokens": 100, "total_tokens": 300},
            },
        )

        metrics = bus.get_state(Channels.TELEMETRY_METRICS)
        self.assertIsNotNone(metrics)
        self.assertTrue(metrics["connected"])
        self.assertEqual(metrics["latency_ms"], 95)
        self.assertEqual(metrics["tokens_step"], 300)
        self.assertEqual(metrics["tokens_session"], 450)
        self.assertEqual(metrics["tokens_remaining"], 550)
        tracker.stop()

    async def test_pauses_agent_and_warns_on_connection_loss(self) -> None:
        bus = MainBus()
        tracker = TelemetryTracker(bus)
        tracker.start()

        controls: list[BusEvent] = []
        bus.subscribe(Channels.AGENT_CONTROL, controls.append)

        await tracker.set_connection(model_connected=False)

        metrics = bus.get_state(Channels.TELEMETRY_METRICS)
        self.assertFalse(metrics["connected"])
        self.assertIsNotNone(metrics["warning"])
        self.assertEqual(controls[-1].payload["action"], "pause")

        await tracker.set_connection(model_connected=True)
        metrics_restored = bus.get_state(Channels.TELEMETRY_METRICS)
        self.assertTrue(metrics_restored["connected"])
        self.assertIsNone(metrics_restored["warning"])
        tracker.stop()


if __name__ == "__main__":
    unittest.main()
