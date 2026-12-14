"""All simctl invocations are mocked. These tests do not access any device."""
from pathlib import Path
import signal
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import capture


class DraftTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name).resolve()
        self.recorder = capture._Recorder()
        self.process = Mock()
        self.process.poll.return_value = None
        self.process.wait.return_value = 0
        launch = patch.object(capture.subprocess, "Popen", return_value=self.process)
        self.launch = launch.start()
        self.addCleanup(launch.stop)
        probe = patch.object(capture.subprocess, "run", return_value=Mock(returncode=0, stdout="h264,120\n"))
        self.probe = probe.start()
        self.addCleanup(probe.stop)
        self.addCleanup(self.recorder.shutdown)

    def begin(self, duration=30):
        status = self.recorder.start("test-device", self.directory, duration)
        command = self.launch.call_args.args[0]
        self.assertEqual(command[:-1], ["xcrun", "simctl", "io", "test-device", "recordVideo", "--codec=h264"])
        self.partial = Path(command[-1])
        self.partial.write_bytes(b"draft")
        return Path(status["file"])

    def finished(self):
        self.recorder.worker.join(timeout=3)
        self.assertFalse(self.recorder.worker.is_alive())
        return self.recorder.status()

    def test_manual_stop_publishes_only_after_finalization(self):
        self.assertEqual(self.recorder.stop(), {"state": "idle", "file": None, "error": None, "elapsed": 0})
        output = self.begin()
        self.assertTrue(output.match("draft-*.mp4"))
        self.assertFalse(output.exists())
        self.assertEqual(self.recorder.status()["state"], "recording")
        with self.assertRaises(RuntimeError):
            self.recorder.start("other-device", self.directory, 5)
        release = threading.Event()
        self.process.wait.side_effect = lambda timeout: 0 if release.wait(2) else 1
        self.assertEqual(self.recorder.stop()["state"], "finishing")
        self.assertEqual(self.recorder.stop()["state"], "finishing")
        self.assertFalse(output.exists())
        release.set()
        self.assertEqual(self.finished()["state"], "ready")
        self.process.send_signal.assert_called_once_with(signal.SIGINT)
        self.assertEqual(output.read_bytes(), b"draft")
        self.assertFalse(self.partial.exists())
        self.assertNotEqual(output, self.begin())

    def test_deadline_without_polling_status(self):
        self.begin(duration=1)
        result = self.finished()
        self.assertEqual(result["state"], "ready")
        self.assertGreaterEqual(result["elapsed"], 1)
        self.process.send_signal.assert_called_once_with(signal.SIGINT)

    def test_shutdown(self):
        self.begin()
        self.recorder.shutdown()
        self.assertEqual(self.recorder.status()["state"], "ready")
        self.process.send_signal.assert_called_once_with(signal.SIGINT)
        with self.assertRaises(RuntimeError):
            self.recorder.start("other", self.directory, 5)

    def test_invalid_arguments_and_launch_failure(self):
        for duration in [True, 0, -1, 1.5]:
            with self.assertRaises(ValueError):
                self.recorder.start("test", self.directory, duration)
        self.launch.assert_not_called()
        self.launch.side_effect = FileNotFoundError("xcrun")
        result = self.recorder.start("test", self.directory, 2)
        self.assertEqual(result["state"], "error")
        self.assertIn("xcrun", result["error"])

    def test_corrupt_file_and_timeout(self):
        self.probe.return_value.returncode = 1
        output = self.begin()
        self.recorder.stop()
        self.assertEqual(self.finished()["state"], "error")
        self.assertFalse(output.exists())
        self.assertFalse(self.partial.exists())
        self.process.wait.side_effect = [subprocess.TimeoutExpired("simctl", 12),
                                         subprocess.TimeoutExpired("simctl", 2), -9]
        self.begin()
        self.recorder.stop()
        self.assertEqual(self.finished()["state"], "error")
        self.process.terminate.assert_called_once()
        self.process.kill.assert_called_once()

    def test_single_frame_draft_is_rejected(self):
        self.probe.return_value.stdout = "h264,1\n"
        output = self.begin()
        self.recorder.stop()
        result = self.finished()
        self.assertEqual(result["state"], "error")
        self.assertIn("слишком короткая", result["error"])
        self.assertFalse(output.exists())
        self.assertFalse(self.partial.exists())

    def test_publish_falls_back_when_hard_links_are_unsupported(self):
        partial, output = self.directory / ".a.mp4", self.directory / "a.mp4"
        partial.write_bytes(b"x")
        with patch.object(Path, "hardlink_to", side_effect=OSError("no links")):
            capture._publish(partial, output)
        self.assertEqual(output.read_bytes(), b"x")
        self.assertFalse(partial.exists())
        partial.write_bytes(b"y")
        with patch.object(Path, "hardlink_to", side_effect=FileExistsError):
            with self.assertRaises(FileExistsError):
                capture._publish(partial, output)
        self.assertEqual(output.read_bytes(), b"x")

    def test_simctl_early_exit(self):
        self.process.poll.return_value = self.process.wait.return_value = 2
        self.recorder.start("test-device", self.directory, 30)
        result = self.finished()
        self.assertEqual(result["state"], "error")
        self.assertIn("simctl", result["error"])
        self.process.send_signal.assert_not_called()
