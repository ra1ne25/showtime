"""AXe 2 dispatch-bound contracts; all device processes are mocked."""

import io
import itertools
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import native_action

AXE2_LINES = ["Loading Xcode frameworks (including SimulatorKit)...\n", "Global setup complete.\n",
              "Performing global setup...\n", "Global setup complete.\n",
              "Batch closed; cleanup=notNeeded\n", "✓ Batch completed successfully (1 steps)\n"]


class Axe2DispatchTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.clock = self.root / "capture.clock.json"
        self.clock.write_text(json.dumps({"ready_ms": 1000, "exit_code": None,
                                          "simulator": "TEST-ONLY"}), encoding="utf-8")
        self.journal = self.root / "actions.json"

    def run_mocked(self, extra, lines, major=2, code=0):
        argv = ["native_action.py", "--axe", "/test-only/axe", "--clock", str(self.clock),
                "--journal", str(self.journal), "--id", "a1", *extra]
        process = mock.Mock(stdout=iter(lines))
        process.wait.return_value = code
        with mock.patch.object(sys, "argv", argv), mock.patch.object(sys, "stdout", io.StringIO()), \
                mock.patch.object(native_action, "axe_major_version", return_value=major), \
                mock.patch.object(native_action.subprocess, "Popen", return_value=process) as popen, \
                mock.patch.object(native_action.time, "time_ns", side_effect=itertools.count(1_100_000_000, 100_000_000)):
            native_action.main()
        return popen

    def test_axe2_tap_uses_last_setup_and_batch_closed_and_disables_post_delay(self):
        popen = self.run_mocked(["--type", "tap", "--point", "12", "22", "--step", "tap -x 12 -y 22"], AXE2_LINES)
        command = popen.call_args.args[0]
        self.assertEqual(command[command.index("--step") + 1], "tap -x 12 -y 22 --post-delay 0")
        event = json.loads(self.journal.read_text())["events"][0]
        # time_ns ticks 100 ms per call: start=1100, lines at 1200..1700; ready=1000.
        self.assertAlmostEqual(event["source_start"], 0.6)   # tap dated at "Batch closed" (1600 ms)
        self.assertAlmostEqual(event["source_end"], 0.6)     # "Batch closed" at 1600 ms
        self.assertTrue(event["alignment"].startswith("axe2_batch_bounds"))
        log = json.loads(Path(event["dispatch_log"]).read_text())
        self.assertEqual(log["axe_major_version"], 2)

    def test_axe2_typing_spans_last_setup_to_batch_closed(self):
        text = self.root / "t.txt"
        text.write_text("ab", encoding="utf-8")
        self.run_mocked(["--type", "type_text", "--text-file", str(text)], AXE2_LINES)
        event = json.loads(self.journal.read_text())["events"][0]
        self.assertAlmostEqual(event["source_start"], 0.5)   # second "Global setup complete." at 1500 ms
        self.assertAlmostEqual(event["source_end"], 0.6)

    def test_explicit_post_delay_is_kept(self):
        popen = self.run_mocked(["--type", "tap", "--point", "12", "22",
                                 "--step", "tap -x 12 -y 22 --post-delay 0.1"], AXE2_LINES)
        command = popen.call_args.args[0]
        self.assertEqual(command[command.index("--step") + 1], "tap -x 12 -y 22 --post-delay 0.1")

    def test_axe2_failed_batch_is_rejected(self):
        lines = ["Global setup complete.\n", "Batch closed; cleanup=notNeeded\n"]
        with self.assertRaises(SystemExit):
            self.run_mocked(["--type", "tap", "--point", "12", "22", "--step", "tap -x 12 -y 22"], lines)
        self.assertFalse(self.journal.exists())

    def test_axe2_long_press_is_rejected_before_dispatch(self):
        with self.assertRaises(SystemExit):
            popen = self.run_mocked(["--type", "long_press", "--point", "12", "22",
                                     "--step", "touch -x 12 -y 22 --down --up --delay 0.6"], AXE2_LINES)
        self.assertFalse(self.journal.exists())

    def test_legacy_lines_still_win_on_axe1(self):
        lines = ["Sending tap\n", "HID event performed successfully.\n"]
        popen = self.run_mocked(["--type", "tap", "--point", "12", "22", "--step", "tap -x 12 -y 22"], lines, major=1)
        command = popen.call_args.args[0]
        self.assertEqual(command[command.index("--step") + 1], "tap -x 12 -y 22")
        event = json.loads(self.journal.read_text())["events"][0]
        self.assertTrue(event["alignment"].startswith("axe_hid_dispatch_log"))


class AxeVersionLookupTests(unittest.TestCase):
    def test_bare_executable_name_is_resolved_through_path(self):
        done = mock.Mock(stdout="2.3.0\n")
        with mock.patch.object(native_action.shutil, "which", return_value="/opt/bin/axe") as which, \
                mock.patch.object(native_action.subprocess, "run", return_value=done) as run:
            self.assertEqual(native_action.axe_major_version(Path("axe")), 2)
        which.assert_called_once_with("axe")
        self.assertEqual(run.call_args.args[0], ["/opt/bin/axe", "--version"])

    def test_missing_or_broken_binary_keeps_the_legacy_contract(self):
        with mock.patch.object(native_action.shutil, "which", return_value=None):
            self.assertEqual(native_action.axe_major_version(Path("no-such-axe")), 0)
        with mock.patch.object(native_action.shutil, "which", return_value="/x/axe"), \
                mock.patch.object(native_action.subprocess, "run", side_effect=OSError("boom")):
            self.assertEqual(native_action.axe_major_version(Path("axe")), 0)


class DoctorAxeVersionTests(unittest.TestCase):
    def diagnose(self, version, script_text):
        import showtime_doctor as doctor
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "scripts").mkdir()
            (root / "scripts" / "native_action.py").write_text(script_text, encoding="utf-8")
            axe = root / "axe"
            axe.write_text("#!/bin/sh\necho %s\n" % version, encoding="utf-8")
            axe.chmod(0o755)
            with mock.patch.object(doctor, "ROOT", root):
                result = doctor.diagnose(doctor.DEFAULT_PROFILE, record=True, axe=str(axe))
        return {entry["name"]: entry for entry in result["missing"]}

    def test_axe2_is_flagged_only_when_the_scripts_cannot_journal_it(self):
        self.assertIn("axe version", self.diagnose("2.3.0", "# old script\n"))
        self.assertNotIn("axe version", self.diagnose("2.3.0", "def axe_major_version(axe): pass\n"))
        self.assertNotIn("axe version", self.diagnose("1.4.0", "# old script\n"))


if __name__ == "__main__":
    unittest.main()
