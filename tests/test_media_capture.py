import unittest

from core.bus import BusEvent, MainBus
from core.channels import Channels
from core.modules.media_capture import AudioSource, MediaCaptureModule, VideoSource


class MediaCaptureTests(unittest.IsolatedAsyncioTestCase):
    async def test_explicit_start_pause_stop_controls_audio_and_video(self) -> None:
        bus = MainBus()
        capture = MediaCaptureModule(bus)
        capture.start()

        audio_events: list[BusEvent] = []
        frame_events: list[BusEvent] = []
        bus.subscribe(Channels.MEDIA_AUDIO_CHUNK, audio_events.append)
        bus.subscribe(Channels.MEDIA_FRAME, frame_events.append)

        # Streams are stopped by default: chunks and frames are ignored
        self.assertFalse(await capture.push_audio_chunk(b"pcm-1"))
        self.assertFalse(await capture.push_video_frame(text_content="def foo(): pass"))

        await capture.start_audio()
        await capture.start_video()

        self.assertTrue(await capture.push_audio_chunk(b"pcm-2"))
        self.assertTrue(await capture.push_video_frame(text_content="def foo(): pass"))
        # Identical frame should not be re-published
        self.assertFalse(await capture.push_video_frame(text_content="def foo(): pass"))
        # Changed frame should be published
        self.assertTrue(await capture.push_video_frame(text_content="def foo(): return 42"))

        await capture.pause_audio()
        self.assertFalse(await capture.push_audio_chunk(b"pcm-3"))

        self.assertEqual(len(audio_events), 1)
        self.assertEqual(len(frame_events), 2)
        await capture.stop()

    async def test_excludes_own_windows_and_switches_sources(self) -> None:
        bus = MainBus()
        capture = MediaCaptureModule(bus)
        capture.start()

        await capture.select_audio_source(AudioSource(id="sys-loopback", name="System", kind="system"))
        await capture.start_video()

        # Frame from excluded own window must be dropped
        self.assertFalse(
            await capture.push_video_frame(text_content="secret hint", window_id="ai-interview-hud")
        )

        # Selecting an own window produces an error status
        await capture.select_video_source(
            VideoSource(id="hud-2", title="HUD", kind="window", is_own_window=True)
        )
        status = bus.get_state(Channels.MEDIA_STATUS)
        self.assertIsNotNone(status)
        self.assertIn("error", status)
        await capture.stop()


if __name__ == "__main__":
    unittest.main()
