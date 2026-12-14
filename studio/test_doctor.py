import os
import tempfile
import unittest
from unittest.mock import patch

import doctor


class DoctorTests(unittest.TestCase):
    def test_missing_dependencies_are_reported_together(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {"SHOWTIME_RUNS": tmp}), \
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
