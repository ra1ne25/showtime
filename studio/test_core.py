import io
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import studio_core as core


class CameraTests(unittest.TestCase):
    def test_nearby_taps_pan_at_constant_zoom(self):
        taps = [{"time": 1.4, "stage_x": 1200}, {"time": 1, "stage_x": 720}]
        segments = core.build_zoom_segments(taps, 4, {"focus": "target"})
        for before, after in zip(segments, segments[1:]):
            self.assertEqual(before[1], after[0])
            self.assertLess(before[0], before[1])
        self.assertEqual(core.zoom_state(segments, 1)[1], 720)
        self.assertAlmostEqual(core.zoom_state(segments, 1.2)[1], 960)
        self.assertEqual(core.zoom_state(segments, 1.4)[:2], (1.42, 1200))
        self.assertEqual(core.zoom_state(segments, 3.5), (1, 960, 960))

    def test_zero_length_transitions_and_last_frame_audio(self):
        taps = [{"time": 0}, {"time": 0.999}]
        audio = core.synth_soundtrack(1, taps, {"in_lead": 0, "out": 0})
        with wave.open(io.BytesIO(audio)) as track:
            self.assertEqual(track.getnchannels(), 2)
            self.assertEqual(track.getnframes(), core.SR)
            self.assertTrue(any(track.readframes(core.SR)))

    def test_invalid_settings(self):
        for params in [{"zoom": 0}, {"zoom": True}, {"hold": -1}, {"out": float("nan")}, {"focus": "bad"}]:
            with self.subTest(params=params), self.assertRaises(ValueError):
                core.build_zoom_segments([], 1, params)

    def test_failed_audit_preserves_previous_video(self):
        with tempfile.TemporaryDirectory() as root:
            run = Path(root) / "run"
            run.mkdir()
            (run / "run.json").write_text("{}")
            (run / "showtime.mp4").write_bytes(b"new")
            exports = Path(root) / "exports"
            target = exports / "run" / "draft.mp4"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"old")
            with patch.object(core, "EXPORTS", exports), \
                    patch.object(core, "probe_video", return_value={"duration": 1}), \
                    patch.object(core, "audit_video", side_effect=RuntimeError("audit failed")):
                with self.assertRaises(RuntimeError):
                    core.render_variant(str(run), name="draft")
                self.assertEqual(target.read_bytes(), b"old")
                core.render_variant(str(run), name="draft", audit=False)
                self.assertEqual(target.read_bytes(), b"new")
                self.assertEqual(core.list_exports()[0]["master"], str((run / "showtime.mp4").resolve()))


if __name__ == "__main__":
    unittest.main()
