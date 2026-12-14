from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import production


def result(returncode=0, stdout="", stderr=""):
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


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

    def fake_run(self, missing_app=False, launch="org.example: 42\n", launchctl="123 0 UIKitApplication:org.example[abc]\n", fail=None):
        calls = []

        def run(args, **kwargs):
            calls.append(args)
            if args[:2] == ["xcode-select", "-p"]:
                return result(stdout="/Applications/Xcode.app/Contents/Developer\n")
            if args[0] == "open":
                return result(0)
            if args[:3] == ["xcrun", "simctl", "launch"]:
                if fail == "launch":
                    return result(1, stderr="Unable to lookup in current state: Shutdown")
                return result(0, stdout=launch)
            if args[:3] == ["xcrun", "simctl", "spawn"]:
                return result(0, stdout=launchctl)
            raise AssertionError(args)
        return run, calls

    def test_launch_opens_active_xcode_simulator_and_verifies(self):
        run, calls = self.fake_run()
        with patch("production.subprocess.run", side_effect=run), patch("production.Path.is_dir", return_value=True):
            outcome = production.dispatch("launch", {"id": "demo"})
        self.assertEqual(outcome, {"launched": True, "window": True})
        self.assertIn(["open", "-a", "/Applications/Xcode.app/Contents/Developer/Applications/Simulator.app",
                       "--args", "-CurrentDeviceUDID", "phone"], calls)
        self.assertIn(["xcrun", "simctl", "launch", "phone", "org.example"], calls)
        self.capture.start.assert_not_called()

    def test_launch_opens_xcode27_device_hub_deep_link(self):
        run, calls = self.fake_run()
        with patch("production.subprocess.run", side_effect=run), \
                patch("production.simulator_app", return_value=None), \
                patch("production.device_hub_app", return_value="/Applications/Xcode.app/Contents/Applications/DeviceHub.app"):
            outcome = production.dispatch("launch", {"id": "demo"})
        self.assertEqual(outcome, {"launched": True, "window": True})
        self.assertIn(["open", "devices://device/open?id=phone"], calls)
        self.assertIn(["xcrun", "simctl", "launch", "phone", "org.example"], calls)
        self.assertFalse(any("Simulator.app" in " ".join(c) for c in calls))

    def test_launch_succeeds_headless_without_simulator_apps(self):
        run, calls = self.fake_run()
        with patch("production.subprocess.run", side_effect=run), \
                patch("production.simulator_app", return_value=None), \
                patch("production.device_hub_app", return_value=None):
            outcome = production.dispatch("launch", {"id": "demo"})
        self.assertEqual(outcome, {"launched": True, "window": False})
        self.assertFalse(any(c[0] == "open" for c in calls))
        self.assertIn(["xcrun", "simctl", "launch", "phone", "org.example"], calls)

    def test_window_open_is_not_enough_for_launch(self):
        run, _ = self.fake_run(launch="")
        with patch("production.subprocess.run", side_effect=run), patch("production.Path.is_dir", return_value=True):
            with self.assertRaisesRegex(ValueError, "подтвердил запуск"):
                production.dispatch("launch", {"id": "demo"})

    def test_launch_requires_running_app(self):
        run, _ = self.fake_run(launchctl="no apps here\n")
        with patch("production.subprocess.run", side_effect=run), patch("production.Path.is_dir", return_value=False):
            with self.assertRaisesRegex(ValueError, "не запустилось"):
                production.dispatch("launch", {"id": "demo"})
        run, _ = self.fake_run(fail="launch")
        with patch("production.subprocess.run", side_effect=run), patch("production.Path.is_dir", return_value=False):
            with self.assertRaisesRegex(ValueError, "Shutdown"):
                production.dispatch("launch", {"id": "demo"})

    def test_simulator_app_requires_active_xcode_developer_dir(self):
        with patch("production.subprocess.run", side_effect=OSError):
            self.assertIsNone(production.simulator_app())

    @patch("production.subprocess.run")
    def test_busy_does_not_switch_app(self, run):
        self.capture.status.return_value = {"state": "recording"}
        with self.assertRaises(ValueError):
            production.dispatch("launch", {"id": "demo"})
        run.assert_not_called()
