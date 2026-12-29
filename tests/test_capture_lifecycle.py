"""Exercise the capture thread lifecycle without reading the real desktop."""

import threading
import unittest

from PIL import Image

from openskydive.capture.capturer import Capturer
from openskydive.capture.gate import ChangeGate
from openskydive.clock import SessionClock
from openskydive.types import DisplayGeometry


class FakeCapture:
    name = "fake"

    def grab(self, display, max_edge):
        return Image.new("RGB", (32, 24), "white")


def capturer(backend, received):
    return Capturer(
        backend,
        DisplayGeometry(1, 0, 0, 32, 24),
        SessionClock(),
        fps=20,
        gate=ChangeGate(heartbeat_s=0),
        on_frame=lambda frame: received.set(),
    )


class TestCapturerLifecycle(unittest.TestCase):
    def test_start_after_stop_resumes_capture(self):
        received = threading.Event()
        capture = capturer(FakeCapture(), received)
        try:
            self.assertIs(capture.start(), capture)
            self.assertTrue(received.wait(2))
            worker = capture._thread
            self.assertIs(capture.start(), capture)
            self.assertIs(capture._thread, worker, "start must be idempotent while running")
            capture.stop()
            received.clear()

            self.assertIs(capture.start(), capture)
            self.assertTrue(received.wait(2), "restarted capturer did not produce a frame")
        finally:
            capture.stop()

    def test_restart_cannot_overlap_a_stopping_worker(self):
        entered, release, received = threading.Event(), threading.Event(), threading.Event()

        class BlockingCapture(FakeCapture):
            def grab(self, display, max_edge):
                entered.set()
                if not release.wait(10):
                    raise RuntimeError("test did not release capture")
                return super().grab(display, max_edge)

        capture = capturer(BlockingCapture(), received)
        capture.start()
        worker = capture._thread
        try:
            self.assertTrue(entered.wait(2))
            capture.stop()  # bounded join: the backend is still in grab()
            self.assertTrue(worker.is_alive())
            with self.assertRaisesRegex(RuntimeError, "still stopping"):
                capture.start()

            release.set()
            capture.stop()
            self.assertFalse(worker.is_alive())
            received.clear()
            capture.start()
            self.assertTrue(received.wait(2))
        finally:
            release.set()
            worker.join(timeout=3)
            capture.stop()

    def test_callback_can_request_stop(self):
        stopped = threading.Event()
        capture = capturer(FakeCapture(), stopped)

        def on_frame(frame):
            capture.stop()
            stopped.set()

        capture.on_frame = on_frame
        try:
            capture.start()
            self.assertTrue(stopped.wait(2))
            capture.stop()
            self.assertEqual(capture.stats["errors"], 0)
        finally:
            capture.stop()
