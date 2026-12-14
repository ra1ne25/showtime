import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import doctor
import studio_core


class DoctorTests(unittest.TestCase):
    def test_missing_dependencies_are_reported_together(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"SHOWTIME_RUNS": tmp}), \
                patch.object(studio_core, "SHIM_DIR", Path(tmp) / "bin"), \
                patch.object(doctor, "command", side_effect=FileNotFoundError("missing")), \
                patch.object(doctor, "package", side_effect=ImportError("missing")):
            result = doctor.check()
        self.assertFalse(result["ok"])
        errors = {c["name"] for c in result["checks"] if c["status"] == "error" and c.get("fix")}
        self.assertTrue({"numpy", "Pillow", "ffmpeg", "ffprobe", "Showtime audit"} <= errors)

    def test_missing_encoder(self):
        with patch.object(doctor, "command", return_value=" V..... libx264 H.264"):
            with self.assertRaisesRegex(ValueError, "aac"):
                doctor.encoders()


class ShimTests(unittest.TestCase):
    def test_shim_finds_ffmpeg_at_run_time_and_translates_vsync(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp, patch.object(studio_core, "SHIM_DIR", Path(tmp) / "shim"):
            fake = Path(tmp) / "fake"
            fake.mkdir()
            (fake / "ffmpeg").write_text('#!/bin/sh\necho "$@"\n')
            (fake / "ffmpeg").chmod(0o755)
            env = {**os.environ, "PATH": f"{fake}:{os.environ['PATH']}"}
            with patch.dict(os.environ, env):
                studio_core.ensure_ffmpeg_shim()
            shim = Path(tmp) / "shim" / "ffmpeg"
            self.assertNotIn(str(fake), shim.read_text())
            env["PATH"] = f"{shim.parent}:{fake}:{os.environ['PATH']}"
            result = subprocess.run([str(shim), "-vsync", "0", "-i", "a.mp4", "-vsync", "cfr"],
                                    capture_output=True, text=True, env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.split(), ["-fps_mode", "passthrough", "-i", "a.mp4", "-fps_mode", "cfr"])
            # With only the shim on PATH it must never call itself (that would loop forever).
            subprocess.run([str(shim), "-version"], capture_output=True, text=True, timeout=20,
                           env={**env, "PATH": str(shim.parent)})
