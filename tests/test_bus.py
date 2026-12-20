import json
import unittest

from core.bridge import StdioBridge
from core.bus import BusEvent, MainBus
from core.channels import Channels
from core.main import register_basic_handlers, seed_initial_state


class MainBusTests(unittest.IsolatedAsyncioTestCase):
    async def test_publish_updates_state_and_notifies_subscribers(self) -> None:
        bus = MainBus()
        received: list[BusEvent] = []
        wildcard: list[BusEvent] = []

        unsub = bus.subscribe(Channels.AGENT_STATE, received.append)
        bus.subscribe("*", wildcard.append)

        await bus.publish(Channels.AGENT_STATE, {"status": "listening", "mode": "auto"})

        self.assertEqual(len(received), 1)
        self.assertEqual(received[0].payload["status"], "listening")
        self.assertEqual(len(wildcard), 1)
        self.assertEqual(
            bus.get_state(Channels.AGENT_STATE),
            {"status": "listening", "mode": "auto"},
        )

        unsub()
        await bus.publish(Channels.AGENT_STATE, {"status": "paused", "mode": "auto"})
        self.assertEqual(len(received), 1)
        self.assertEqual(len(wildcard), 2)

    async def test_stdio_bridge_handles_publish_snapshot_and_ping(self) -> None:
        bus = MainBus()
        await seed_initial_state(bus)
        register_basic_handlers(bus)

        sent_lines: list[str] = []
        bridge = StdioBridge(bus, writer=sent_lines.append)
        bridge.start()

        await bridge.handle_line(json.dumps({"type": "ping"}))
        await bridge.handle_line(json.dumps({"type": "get_snapshot"}))
        await bridge.handle_line(
            json.dumps(
                {
                    "type": "publish",
                    "channel": Channels.AGENT_CONTROL,
                    "payload": {"action": "start"},
                }
            )
        )

        bridge.stop()

        messages = [json.loads(line) for line in sent_lines]
        self.assertEqual(messages[0], {"type": "pong"})
        self.assertEqual(messages[1]["type"], "snapshot")
        self.assertIn(Channels.AGENT_STATE, messages[1]["state"])

        agent_state_events = [
            m
            for m in messages
            if m.get("type") == "event" and m.get("channel") == Channels.AGENT_STATE
        ]
        self.assertEqual(len(agent_state_events), 1)
        self.assertEqual(agent_state_events[0]["payload"]["status"], "listening")


if __name__ == "__main__":
    unittest.main()
