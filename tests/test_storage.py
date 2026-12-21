import tempfile
import unittest
from pathlib import Path

from core.bus import MainBus
from core.channels import Channels
from core.modules.storage import ProfileStorageModule


class ProfileStorageTests(unittest.IsolatedAsyncioTestCase):
    async def test_history_disabled_by_default_and_records_when_enabled(self) -> None:
        bus = MainBus()
        with tempfile.TemporaryDirectory() as tmpdir:
            storage = ProfileStorageModule(bus, storage_dir=Path(tmpdir))
            storage.start()

            await bus.publish(Channels.STT_TRANSCRIPT_UPDATE, {"text": "Should not be saved"})
            self.assertEqual(storage.get_history()["items"], [])

            await storage.set_history_enabled(True)
            await bus.publish(Channels.STT_TRANSCRIPT_UPDATE, {"text": "What is GIL?"})
            await bus.publish(
                Channels.AI_HINT_UPDATE,
                {"kind": "plan", "text": "Global Interpreter Lock in CPython"},
            )
            await storage.mark_topic_for_review("Python GIL")

            history = storage.get_history()
            self.assertEqual(len(history["items"]), 2)
            self.assertEqual(history["review_topics"], ["Python GIL"])

            # Verify persistence on disk without raw media
            reloaded = ProfileStorageModule(bus, storage_dir=Path(tmpdir))
            self.assertEqual(len(reloaded.get_history()["items"]), 2)
            self.assertEqual(reloaded.get_history()["review_topics"], ["Python GIL"])
            storage.stop()

    async def test_saves_and_broadcasts_profile(self) -> None:
        bus = MainBus()
        with tempfile.TemporaryDirectory() as tmpdir:
            storage = ProfileStorageModule(bus, storage_dir=Path(tmpdir))
            storage.start()

            await storage.save_profile(
                {"role": "QA Engineer", "skills": ["Pytest", "Playwright"], "projects": ["E2E Suite"]}
            )

            event_state = bus.get_state(Channels.STORAGE_HISTORY_EVENT)
            self.assertEqual(event_state["type"], "profile_updated")
            self.assertEqual(event_state["profile"]["role"], "QA Engineer")
            storage.stop()


if __name__ == "__main__":
    unittest.main()
