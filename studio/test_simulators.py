"""Unit tests never call the installed simulator or start a device."""
import json
import subprocess
import unittest
from unittest.mock import call, patch

import simulators


def inventory(state="Booted"):
    row = {"name": "iPhone", "udid": "device-1", "state": state, "isAvailable": True}
    return json.dumps({"devices": {
        "com.apple.CoreSimulator.SimRuntime.iOS-27-2": [
            row | {"udid": "device-2", "state": "Shutdown"}, row, row | {"isAvailable": False}],
        "com.apple.CoreSimulator.SimRuntime.tvOS-27-2": [row],
        "com.apple.CoreSimulator.SimRuntime.iOS-27-2-iPhone19-4": [row | {"udid": "device-3"}],
    }}).encode()


class SimulatorTests(unittest.TestCase):
    @patch.object(simulators, "_run", return_value=inventory())
    def test_available_ios_devices(self, run):
        devices = simulators.devices()
        self.assertEqual([d["id"] for d in devices], ["device-1", "device-3", "device-2"])
        self.assertEqual(devices[0], {"id": "device-1", "name": "iPhone", "runtime": "iOS 27.2",
                                      "state": "Booted"})
        run.assert_called_once_with("xcrun", "simctl", "list", "devices", "--json")

    @patch.object(simulators, "_run")
    def test_apps_user_first_and_display_names(self, run):
        apps = {"com.apple.mobilesafari": {"ApplicationType": "System", "CFBundleName": "MobileSafari",
                                          "CFBundleDisplayName": "Safari", "IsHidden": "0"},
                "org.demo": {"ApplicationType": "User", "CFBundleName": "Заметки"},
                "org.hidden": {"IsHidden": "1"}, "org.internal": {"SBAppTags": ["hidden"]}}
        run.side_effect = [inventory(), b"plist", json.dumps(apps).encode()]
        self.assertEqual(simulators.apps("device-1"), [
            {"id": "org.demo", "name": "Заметки"}, {"id": "com.apple.mobilesafari", "name": "Safari"}])
        self.assertEqual(run.call_args_list[1:], [
            call("xcrun", "simctl", "listapps", "device-1"),
            call("plutil", "-convert", "json", "-o", "-", "-", data=b"plist")])

    @patch.object(simulators, "_run", return_value=inventory())
    def test_invalid_selection_and_unbooted_apps_never_start_anything(self, run):
        for action, device_id in [(simulators.apps, "device-2"), (simulators.apps, "booted"),
                                  (simulators.boot, "iPhone"), (simulators.boot, "stale")]:
            with self.assertRaises(ValueError):
                action(device_id)
        self.assertEqual(simulators.boot("device-1")["state"], "Booted")
        self.assertEqual(run.call_args_list, [call("xcrun", "simctl", "list", "devices", "--json")] * 5)

    @patch.object(simulators, "_run", side_effect=[inventory("Shutdown"), b"", inventory()])
    def test_explicit_boot_waits_and_refreshes(self, run):
        self.assertEqual(simulators.boot("device-1")["state"], "Booted")
        self.assertEqual(run.call_args_list[1], call("xcrun", "simctl", "bootstatus", "device-1", "-b", timeout=120))

    @patch.object(simulators.sys, "platform", "darwin")
    @patch.object(simulators.subprocess, "run")
    def test_missing_xcode_timeout_and_unreadable_output(self, run):
        run.side_effect = [FileNotFoundError(), subprocess.TimeoutExpired("simctl", 15),
                           subprocess.CompletedProcess([], 1, b"", b"xcrun: error: unable to find utility"),
                           subprocess.CompletedProcess([], 0, b"malformed", b"")]
        for hint in ["Xcode", "15", "Xcode", "ответ"]:
            with self.assertRaisesRegex(RuntimeError, hint):
                simulators.devices()


if __name__ == "__main__":
    unittest.main()
