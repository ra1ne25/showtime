import io
import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PIL import Image

import studio_core as core


class LibraryTests(unittest.TestCase):
    def test_discover_master_in_run(self):
        with tempfile.TemporaryDirectory() as root:
            run = Path(root) / "demo"
            run.mkdir()
            (run / "run.json").write_text("{}")
            (run / "showtime.mp4").touch()
            (run / ".hidden.mp4").touch()
            info = dict(duration=1, frames=60, fps="60/1", audio=None, width=1920, height=1920)
            with patch.object(core, "runs_root", return_value=Path(root)), patch.object(
                core, "_video_metadata", return_value=(info, "digest")
            ):
                runs = core.list_runs()
            self.assertEqual(runs[0]["videos"][0]["fps"], "60/1")
            self.assertEqual([v["id"] for v in runs[0]["videos"]], ["showtime.mp4"])


class StaticCameraTests(unittest.TestCase):
    def test_static_camera_is_one_constant_close_up_without_taps(self):
        segments = core.build_zoom_segments([], 10, {"zoom": 1.5, "focus": "static"})
        self.assertEqual(len(segments), 1)
        for t in (0, 4.2, 9.99):
            z, cx, cy = core.zoom_state(segments, t)
            self.assertEqual((z, cx, cy), (1.5, core.W / 2, core.H / 2))
        # Taps are ignored: the camera never moves toward them.
        taps = [{"time": 2.0, "stage_x": 300, "stage_y": 300}]
        self.assertEqual(core.build_zoom_segments(taps, 10, {"zoom": 1.5, "focus": "static"}), segments)

    def test_static_camera_does_not_need_events_but_other_modes_do(self):
        self.assertFalse(core.zoom_needs_events({"zoom": 1.4, "focus": "static"}))
        self.assertFalse(core.zoom_needs_events(None))
        for zoom in ({"zoom": 1.4}, {"zoom": 1.4, "focus": "target"}, True):
            self.assertTrue(core.zoom_needs_events(zoom))

    def test_static_camera_makes_no_whoosh(self):
        quiet = core.synth_soundtrack(3.0, [], {"zoom": 1.4, "focus": "static"}, "soft", 1.0)
        self.assertTrue(quiet)


class EditReadinessTests(unittest.TestCase):
    def test_editor_only_offers_what_the_run_can_do(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "run.json").write_text(json.dumps({"artifacts": {}}))
            self.assertEqual(core.edit_readiness(run), {"events": False, "stage": False})
            (run / "stage").mkdir()
            (run / "stage/geometry.json").write_text(json.dumps({"screen": [0, 0, 100, 200]}))
            # Geometry alone does not allow backgrounds: the layers and the render report are required.
            self.assertEqual(core.edit_readiness(run), {"events": False, "stage": False})
            (run / "edit").mkdir()
            (run / "edit/events.json").write_text(json.dumps({"events": [{"type": "tap", "time": 1, "x": 1, "y": 1}]}))
            self.assertEqual(core.edit_readiness(run), {"events": True, "stage": False})
            for name in ("stage/device-layer.png", "stage/screen-mask.png", "showtime.render.json"):
                (run / name).write_bytes(b"x")
            self.assertEqual(core.edit_readiness(run), {"events": True, "stage": True})
            (run / "edit/events.json").write_text(json.dumps({"events": [{"type": "scroll", "time": 1}]}))
            self.assertFalse(core.edit_readiness(run)["events"])

    def test_finds_files_where_the_showtime_pipeline_puts_them(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "run.json").write_text(json.dumps({"artifacts": {}}))
            geometry = {"screen": [0, 0, 100, 200]}
            (run / "take-final/edit").mkdir(parents=True)
            events = run / "take-final/edit/events.json"
            events.write_text(json.dumps({"events": [{"type": "tap", "time": 1, "x": 1, "y": 1}]}))
            (run / "render-work").mkdir()
            (run / "render-work/geometry.json").write_text(json.dumps(geometry))
            for name in ("render-work/device-layer.png", "render-work/screen-mask.png", "showtime.render.json"):
                (run / name).write_bytes(b"x")
            self.assertEqual(core.find_events_file(run), events.resolve())
            self.assertEqual(core.find_stage_dir(run), run / "render-work")
            self.assertEqual(core.edit_readiness(run), {"events": True, "stage": True})
            self.assertEqual(core.events_for_master(run, run / "showtime.mp4")["screen"], geometry["screen"])
            # Rehearsal and preview takes are not the run's events.
            events.unlink()
            (run / "previews/edit").mkdir(parents=True)
            (run / "previews/edit/events.json").write_text(json.dumps({"events": [{"type": "tap", "time": 1}]}))
            self.assertIsNone(core.find_events_file(run))

    def test_render_report_cannot_point_outside_the_run(self):
        with tempfile.TemporaryDirectory() as td, tempfile.TemporaryDirectory() as other:
            run = Path(td)
            (run / "run.json").write_text("{}")
            stray = Path(other) / "events.json"
            stray.write_text(json.dumps({"events": [{"type": "tap", "time": 1, "x": 1, "y": 1}]}))
            (run / "showtime.render.json").write_text(json.dumps({"events_source": {"path": str(stray)}}))
            self.assertIsNone(core.find_events_file(run))

    def test_list_runs_reports_readiness(self):
        with tempfile.TemporaryDirectory() as td:
            run = Path(td) / "r"
            run.mkdir()
            (run / "run.json").write_text("{}")
            with patch.object(core, "runs_root", return_value=Path(td)):
                self.assertEqual(core.list_runs()[0]["edit"], {"events": False, "stage": False})


class BackgroundTests(unittest.TestCase):
    def setUp(self):
        size = patch.multiple(core, W=12, H=12)
        size.start()
        self.addCleanup(size.stop)
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.stage = self.root / "stage"
        self.stage.mkdir()
        self.master = self.root / "showtime.mp4"

    def test_colors_and_centered_cover(self):
        self.assertEqual(core.background_image("#102030").getpixel((5, 4)), (16, 32, 48))
        gradient = core.background_image("#ff0000:#0000ff")
        self.assertEqual(gradient.getpixel((11, 0)), (255, 0, 0))
        self.assertEqual(gradient.getpixel((0, 11)), (0, 0, 255))
        self.assertEqual(gradient.getpixel((0, 5)), gradient.getpixel((11, 5)))
        image = Image.new("RGB", (24, 12), "black")
        image.paste("white", (6, 0, 18, 12))
        for suffix in ("png", "jpg"):
            path = self.root / ("wide." + suffix)
            image.save(path, quality=100)
            fitted = core.background_image(str(path))
            self.assertEqual(fitted.size, (12, 12))
            self.assertGreater(np.asarray(fitted).min(), 250)
        for invalid in ("#123", "#00FFgg", "relative.png", "#111111:#222"):
            with self.assertRaises(ValueError):
                core.background_image(invalid)

    def test_gradient_angles_match_css(self):
        colors = "#000000:#ffffff"
        default = core.background_image(colors)
        np.testing.assert_array_equal(default, core.background_image(colors + "@180"))
        upward = core.background_image(colors + "@0")
        self.assertEqual(upward.getpixel((0, 0)), (255, 255, 255))
        self.assertEqual(upward.getpixel((0, 11)), (0, 0, 0))
        diagonal = core.background_image(colors + "@45")
        self.assertEqual(diagonal.getpixel((0, 11)), (0, 0, 0))
        self.assertEqual(diagonal.getpixel((11, 0)), (255, 255, 255))
        np.testing.assert_array_equal(diagonal, core.background_image(colors + "@-315.0"))
        with self.assertRaises(ValueError):
            core.background_image(colors + "@nan")

    def test_preview_seeks_and_reuses_frames_until_replacement(self):
        self.master.touch()
        info = dict(width=12, height=12, fps="60/1", duration=1, frames=60)
        raw = Image.new("RGB", (12, 12), "red").tobytes()
        self.addCleanup(core._decode_frame.cache_clear)
        with patch.object(core, "_video_metadata", return_value=(info, "digest")), \
                patch.object(core.subprocess, "check_output", return_value=raw) as decode:
            preview = core.preview_frame(self.master, 0.5, None, None)
            with Image.open(io.BytesIO(preview)) as image:
                self.assertEqual(image.format, "JPEG")
                self.assertGreater(image.getpixel((2, 2))[0], 245)
            self.assertEqual(preview, core.preview_frame(self.master, 0.502, None, None))
            decode.assert_called_once()
            self.master.write_bytes(b"replacement")
            core.preview_frame(self.master, 0.5, None, None)
            self.assertEqual(decode.call_count, 2)
            with self.assertRaises(ValueError):
                core.preview_frame(self.master, -1, None, None)

    def test_transparent_preview_and_export_preserve_edge_alpha(self):
        self.master.touch()
        geometry = {"device": [2, 1, 8, 10], "screen": [3, 2, 6, 8]}
        (self.stage / "geometry.json").write_text(json.dumps(geometry))
        layer = Image.new("RGBA", (12, 12))
        layer.paste((200, 120, 50, 128), (2, 1, 10, 11))
        layer.save(self.stage / "device-layer.png")
        Image.new("L", (6, 8), 255).save(self.stage / "screen-mask.png")
        path = self.root / "background.png"
        Image.new("RGBA", (12, 12), (10, 20, 30, 85)).save(path)
        info = dict(width=12, height=12, fps="60/1", duration=1, frames=60)
        raw = Image.new("RGB", (12, 12), "blue").tobytes()
        with patch.object(core, "_video_metadata", return_value=(info, "digest")), \
                patch.object(core, "_decode_frame", return_value=raw):
            for render in (core.preview_frame, core.export_png):
                with Image.open(io.BytesIO(render(self.master, 0, None, "transparent"))) as image:
                    self.assertEqual((image.format, image.mode), ("PNG", "RGBA"))
                    self.assertEqual(image.getpixel((0, 0))[3], 0)
                    self.assertEqual(image.getpixel((2, 1)), (200, 120, 50, 128))
                    self.assertEqual(image.getpixel((4, 3)), (0, 0, 255, 255))
            with Image.open(io.BytesIO(core.export_png(self.master, 0, None, str(path)))) as image:
                self.assertEqual(image.getpixel((0, 0)), (10, 20, 30, 85))
            with Image.open(io.BytesIO(core.preview_frame(self.master, 0, None, str(path)))) as image:
                self.assertEqual(image.format, "JPEG")
        self.assertEqual(core.background_image(str(path)).mode, "RGB")
        with self.assertRaises(ValueError):
            core.prepare_stage(self.master, "transparent")

    def test_device_mask_and_geometry(self):
        geometry = {"device": [2, 1, 8, 10], "screen": [3, 2, 6, 8]}
        (self.stage / "geometry.json").write_text(json.dumps(geometry))
        layer = Image.new("RGBA", (12, 12))
        layer.paste("silver", (2, 1, 10, 11))
        layer.save(self.stage / "device-layer.png")
        mask = Image.new("L", (6, 8), 255)
        mask.putpixel((0, 0), 0)
        mask.save(self.stage / "screen-mask.png")
        canvas, box, alpha = core.prepare_stage(self.master, "#ff0000")
        canvas.paste(Image.new("RGB", (6, 8), "blue"), box, alpha)
        self.assertEqual(canvas.getpixel((0, 0)), (255, 0, 0))
        self.assertEqual(canvas.getpixel((3, 2)), (192, 192, 192))
        self.assertEqual(canvas.getpixel((4, 3)), (0, 0, 255))
        with self.assertRaises(ValueError):
            core.prepare_stage(self.root / "raw.mp4", "#ffffff")
        mask.resize((7, 8)).save(self.stage / "screen-mask.png")
        with self.assertRaisesRegex(ValueError, "Screen mask"):
            core.prepare_stage(self.master, "#ffffff")
        geometry["screen"] = [0, 0, 6, 8]
        (self.stage / "geometry.json").write_text(json.dumps(geometry))
        with self.assertRaisesRegex(ValueError, "inside the device"):
            core.prepare_stage(self.master, "#ffffff")


class SoundTests(unittest.TestCase):
    @staticmethod
    def samples(**kwargs):
        audio = core.synth_soundtrack(3, [{"time": 1}], {}, **kwargs)
        with wave.open(io.BytesIO(audio)) as track:
            data = track.readframes(track.getnframes())
        return np.frombuffer(data, "<i2").astype(float).reshape(-1, 2) / 32768

    def test_default_click_and_quiet_camera(self):
        soft = self.samples()
        minimal = self.samples(preset="minimal")
        tap = core.SR
        np.testing.assert_array_equal(soft, self.samples(preset="soft"))
        np.testing.assert_array_equal(soft[tap:2 * tap], minimal[tap:2 * tap])
        self.assertFalse(minimal[:tap].any())
        self.assertFalse(minimal[tap + round(0.042 * core.SR):].any())
        self.assertAlmostEqual(np.max(np.abs(minimal)), 0.34, places=3)
        for transition in (soft[:tap], soft[2 * tap:]):
            self.assertGreater(np.max(np.abs(transition)), 0.02)
            self.assertLess(np.max(np.abs(transition)), 0.06)

    def test_linear_gain_after_peak_control(self):
        for preset in core.SOUND_PRESETS:
            with self.subTest(preset=preset):
                full = self.samples(preset=preset)
                self.assertLess(np.max(np.abs(full)), 0.64)
                self.assertFalse(self.samples(preset=preset, volume=0).any())
                half = self.samples(preset=preset, volume=0.5)
                np.testing.assert_allclose(half, full / 2, atol=1 / 32768)

    def test_invalid_audio_parameters(self):
        for value in (-0.1, 1.1, float("nan"), True, "0.5"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                core.synth_soundtrack(1, [], None, volume=value)
        with self.assertRaises(ValueError):
            core.synth_soundtrack(1, [], None, preset="unknown")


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
            with patch.object(core, "exports_root", return_value=exports), \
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
