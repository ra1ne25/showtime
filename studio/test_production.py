from pathlib import Path
import unittest
from unittest.mock import patch

import production


class ProductionTests(unittest.TestCase):
    def setUp(self):
        self.project = {"path": "/tmp/demo", "brief": {"device": "phone", "app": "org.example", "duration": 15}}
        self.capture = self.enter_patch("capture")
        self.capture.status.return_value = {"state": "idle"}
        self.enter_patch("projects").get.return_value = self.project
        self.enter_patch("simulators").apps.return_value = [{"id": "org.example"}]

    def enter_patch(self, name):
        mock = patch.object(production, name)
        self.addCleanup(mock.stop)
        return mock.start()

    def test_recording_needs_confirmation_and_uses_saved_settings(self):
        with self.assertRaises(ValueError):
            production.dispatch("record", {"id": "demo"})
        self.capture.start.assert_not_called()
        production.dispatch("record", {"id": "demo", "confirm": True, "device": "other"})
        self.capture.start.assert_called_once_with("phone", Path("/tmp/demo"), 15)

    @patch("production.subprocess.run")
    def test_launch_does_not_record(self, run):
        run.return_value.returncode = 0
        production.dispatch("launch", {"id": "demo"})
        self.assertEqual(run.call_args.args[0], ["xcrun", "simctl", "launch", "phone", "org.example"])
        self.capture.start.assert_not_called()

    @patch("production.subprocess.run")
    def test_busy_does_not_switch_app(self, run):
        self.capture.status.return_value = {"state": "recording"}
        with self.assertRaises(ValueError):
            production.dispatch("launch", {"id": "demo"})
        run.assert_not_called()
