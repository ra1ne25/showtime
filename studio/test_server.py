import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlencode

import server


class GalleryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_port
        cls.origin = f"http://127.0.0.1:{cls.port}"
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name).resolve()
        self.run = self.base / "runs" / "demo"
        self.run.mkdir(parents=True)
        self.video = self.run / "showtime.mp4"
        self.video.write_bytes(b"0123456789")
        self.payload = {"run": "demo", "zoom": {"zoom": 1.42, "focus": "target"}, "sound": True}
        roots = patch.multiple(server.core, runs_root=lambda: self.run.parent, exports_root=lambda: self.base / "exports")
        roots.start()
        self.addCleanup(roots.stop)

    def request(self, path, method="GET", body=None, **headers):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            conn.request(method, path, body, headers)
            response = conn.getresponse()
            return response.status, response.read(), response.headers
        finally:
            conn.close()

    def render(self, payload, **headers):
        defaults = {"Content-Type": "application/json", "Origin": self.origin}
        status, body, _ = self.request("/api/render", "POST", json.dumps(payload), **(defaults | headers))
        return status, json.loads(body)

    def post(self, route, payload):
        return self.request(route, "POST", json.dumps(payload), Origin=self.origin,
                            **{"Content-Type": "application/json"})

    def test_assets_and_version(self):
        health = json.loads(self.request("/api/health")[1])
        self.assertEqual(health["api"], 6)
        self.assertEqual(health["version"], server.VERSION)
        status, body, headers = self.request("/favicon.ico")
        self.assertEqual((status, headers["Content-Type"]), (200, "image/svg+xml"))
        self.assertTrue(body.startswith(b"<svg"))

    def test_gallery_html_ids_are_unique_and_scripts_find_their_elements(self):
        import re
        html = server.PAGE.read_text(encoding="utf-8")
        ids = re.findall(r'\sid="([^"]+)"', html)
        self.assertEqual([i for i in set(ids) if ids.count(i) > 1], [])
        script = server.PAGE.with_name("gallery.js").read_text(encoding="utf-8")
        missing = sorted({i for i in re.findall(r"\$\('([A-Za-z][\w-]*)'\)", script)} - set(ids))
        self.assertEqual(missing, [])

    def test_gallery_script_never_reassigns_a_const(self):
        import re
        script = server.PAGE.with_name("gallery.js").read_text(encoding="utf-8")
        names = re.findall(r"^const (\w+)\s*=", script, flags=re.M)
        bad = [n for n in names if len(re.findall(rf"(?<![\w.$]){n}\s*=(?![=>])", script)) > 1]
        self.assertEqual(bad, [])

    def test_unexpected_error_is_json_not_a_dropped_connection(self):
        with patch.object(server.core, "list_runs", side_effect=RuntimeError("boom")):
            status, body, _ = self.request("/api/works")
        self.assertEqual(status, 500)
        self.assertEqual(json.loads(body), {"error": "boom"})
        with patch.object(server, "PAGE", self.base / "gallery.html"):
            for name, mime in [("gallery.css", "text/css"), ("gallery.js", "text/javascript")]:
                (self.base / name).write_bytes(b"asset")
                status, data, headers = self.request("/" + name + "?v=5")
                self.assertEqual((status, data, headers.get_content_type()), (200, b"asset", mime))

    def test_folder_navigation(self):
        (self.run / "run.json").write_text("{}")
        for name in ("Archive", ".hidden"):
            (self.run.parent / name).mkdir()
        with patch.object(Path, "home", return_value=self.run.parent):
            status, body, _ = self.post("/api/browse", {"path": ""})
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), {"path": str(self.run.parent), "parent": str(self.base),
                                           "folders": ["Archive", "demo"], "videos": [], "run": False, "projects": 1})
        for name in ["Take.MP4", "photo.jpg", ".preview.mp4"]:
            (self.run / name).touch()
        (self.run / "linked.mp4").symlink_to(self.video)
        child = json.loads(self.post("/api/browse", {"path": str(self.run)})[1])
        self.assertTrue(child["run"])
        self.assertEqual(child["videos"], ["showtime.mp4", "Take.MP4"])
        self.assertEqual(child["folders"], [])
        for value in [None, "relative", str(self.video), str(self.base / "missing")]:
            self.assertEqual(self.post("/api/browse", {"path": value})[0], 400)

    def test_native_video_picker(self):
        with patch.object(server.sys, "platform", "darwin"), patch.object(server.subprocess, "run") as picker:
            picker.return_value.returncode = 0
            picker.return_value.stdout = str(self.video) + "\n"
            status, body, _ = self.post("/api/choose", {"video": True})
            self.assertEqual((status, json.loads(body)), (200, {"path": str(self.video)}))
            self.assertIn("public.mpeg-4", picker.call_args.args[0][-1])

    def test_select_external_video(self):
        external = self.base / "my clip.MP4"
        external.write_bytes(b"abcdefgh")
        info = {"width": 720, "height": 1280, "duration": 1.5}
        with patch.object(server.core, "probe_video", return_value=info) as probe:
            status, body, _ = self.post("/api/select-video", {"path": str(external)})
            probe.assert_called_once_with(external)
        selected = json.loads(body)
        self.assertEqual((status, selected["path"], selected["info"]), (200, str(external), info))
        url = selected["url"]
        self.assertRegex(url, r"^/selected/[0-9a-f]{32}$")
        self.assertEqual(self.request(url, Range="bytes=2-4")[:2], (206, b"cde"))
        status, data, headers = self.request(url, "HEAD")
        self.assertEqual((status, data, headers["Content-Length"]), (200, b"", "8"))
        self.assertEqual(self.request("/media?" + urlencode({"p": external}))[0], 404)
        self.assertEqual(self.request(url + "bad")[0], 404)
        external.write_bytes(b"replaced video")
        self.assertEqual(self.request(url)[0], 404)

    def test_video_selection_limit_and_validation(self):
        for path in ["clip.mp4", str(self.video.parent), str(self.base / "missing.mp4"), None]:
            self.assertEqual(self.post("/api/select-video", {"path": path})[0], 400)
        with patch.object(server.core, "probe_video", side_effect=StopIteration):
            self.assertEqual(self.post("/api/select-video", {"path": str(self.video)})[0], 400)
        with patch.object(server.core, "probe_video", return_value={}):
            urls = []
            for index in range(21):
                clip = self.base / f"{index}.mp4"
                clip.write_bytes(b"clip")
                urls.append(json.loads(self.post("/api/select-video", {"path": str(clip)})[1])["url"])
            self.assertEqual(self.request(urls[0])[0], 404)
            self.assertEqual(self.request(urls[1])[0], 200)
            self.assertEqual(json.loads(self.post("/api/select-video", {"path": str(clip)})[1])["url"], urls[-1])

    def test_preview_and_render_use_selected_master(self):
        source = self.run / "takes" / "second.mp4"
        source.parent.mkdir()
        source.write_bytes(b"mp4")
        video = {"id": "takes/second.mp4", "resolution": "1920x1920", "fps": "60/1"}
        records = [{"run_id": "demo", "dir": str(self.run), "videos": [video]}]
        selected = self.payload | {"master": video["id"]}
        with patch.object(server.core, "list_runs", return_value=records), \
                patch.object(server.core, "render_variant", return_value={}) as render, \
                patch.object(server.core, "preview_frame", return_value=b"jpeg") as preview:
            with server.RENDER_LOCK:
                status, data, headers = self.post("/api/preview", selected | {"time": 1.5})
            self.assertEqual((status, data, headers.get_content_type()), (200, b"jpeg", "image/jpeg"))
            preview.assert_called_once_with(source, 1.5, selected["zoom"], None)
            render.assert_not_called()
            self.assertEqual(self.render(selected)[0], 200)
            self.assertEqual(render.call_args.kwargs["master"], video["id"])
            for change in [{"master": "showtime.mp4"}, {"master": str(source)}, {"background": "#123456"}]:
                self.assertEqual(self.render(selected | change)[0], 400)
                self.assertEqual(self.post("/api/preview", selected | change | {"time": 0})[0], 400)
            for seconds in [-1, 10**400, None, True, "2.5", float("nan"), float("inf")]:
                self.assertEqual(self.post("/api/preview", selected | {"time": seconds})[0], 400)
            self.assertEqual(self.post("/api/preview", selected)[0], 400)
            for key, value in [("fps", "30/1"), ("fps", "0/0"), ("resolution", "720x1280")]:
                with patch.dict(video, {key: value}):
                    self.assertEqual(self.render(selected)[0], 400)
                    self.assertEqual(self.render(selected | {"zoom": None})[0], 200)
                    self.assertEqual(self.post("/api/preview", selected | {"zoom": None, "time": 0})[0], 200)

    def test_png_export_and_transparent_preview(self):
        video = {"id": "showtime.mp4", "resolution": "1920x1920", "fps": "60/1"}
        records = [{"run_id": "demo", "dir": str(self.run), "videos": [video]}]
        with patch.object(server.core, "list_runs", return_value=records), \
                patch.object(server.core, "export_png", create=True, return_value=b"full") as export, \
                patch.object(server.core, "preview_frame", return_value=b"small") as preview:
            transparent = self.payload | {"background": "transparent"}
            self.assertEqual(self.render(transparent)[0], 400)
            self.assertEqual(self.post("/api/png", transparent)[0], 400)
            for route, payload, expected in [("/api/preview", transparent, b"small"),
                                              ("/api/png", self.payload, b"full"),
                                              ("/api/png", transparent, b"full")]:
                status, body, headers = self.post(route, payload | {"time": 0.75})
                self.assertEqual((status, body, headers.get_content_type()), (200, expected, "image/png"))
            preview.assert_called_once_with(self.video, 0.75, self.payload["zoom"], "transparent")
            export.assert_called_with(self.video, 0.75, self.payload["zoom"], "transparent")

    def test_gallery_routes(self):
        self.assertEqual(self.request("/")[1], server.PAGE.read_bytes())
        self.assertEqual(json.loads(self.request("/api/works")[1]), {"runs": [], "exports": []})
        with patch("doctor.check", return_value={"checks": []}):
            self.assertEqual(json.loads(self.request("/api/doctor")[1]), {"checks": []})

    def test_sound_and_folders(self):
        with patch.object(server.folders, "CONFIG", self.base / "settings.json"):
            response = self.request("/api/folders", "POST", json.dumps({"runs": str(self.run)}),
                                    Origin=self.origin, **{"Content-Type": "application/json"})
            self.assertEqual(response[0], 200)
            self.assertEqual(json.loads(self.request("/api/folders")[1])["runs"], str(self.run))
        self.assertEqual(self.request("/api/sound?preset=minimal&volume=0.5")[1][:4], b"RIFF")
        self.assertEqual(self.request("/api/sound?volume=8")[0], 400)

    def test_health_and_port_conflict(self):
        self.assertEqual(server.ensure_server(self.port), self.origin + "/")
        with patch.object(server.Handler, "do_GET", lambda handler: handler._json(200, {"ok": True})):
            with self.assertRaises(OSError):
                server.ensure_server(self.port)

    def test_range_and_head(self):
        path = "/media?" + urlencode({"p": self.video})
        status, data, headers = self.request(path, Range="bytes=1-3")
        self.assertEqual((status, data, headers["Content-Range"]), (206, b"123", "bytes 1-3/10"))
        self.assertEqual(self.request(path, Range="bytes=-2")[1], b"89")
        self.assertEqual(self.request(path, Range="bytes=8-")[1], b"89")
        self.assertEqual(self.request(path, Range="bytes=10-")[0], 416)
        status, data, headers = self.request(path, "HEAD")
        self.assertEqual((status, data, headers["Content-Length"]), (200, b"", "10"))

    def test_media_is_scoped_to_library(self):
        other = self.base / "elsewhere.mp4"
        other.write_bytes(b"video")
        link = self.run / "linked.mp4"
        link.symlink_to(other)
        for file in (link, other):
            self.assertEqual(self.request("/media?" + urlencode({"p": file}))[0], 404)

    def test_browser_request_validation(self):
        self.assertEqual(self.request("/api/works", Host="example.org")[0], 403)
        self.assertEqual(self.render(self.payload, Origin="https://example.org")[0], 403)
        self.assertEqual(self.render(self.payload, **{"Content-Type": "text/plain"})[0], 415)
        for change in [{"sound": "yes"}, {"name": "custom"}, {"zoom": {"zoom": 0}}, {"run": "unlisted"}]:
            self.assertEqual(self.render(self.payload | change)[0], 400)
        with server.RENDER_LOCK:
            self.assertEqual(self.render(self.payload)[0], 409)

    def test_render_requires_listed_master_and_generates_distinct_names(self):
        records = [{"run_id": "demo", "dir": str(self.run), "videos": []}]
        with patch.object(server.core, "list_runs", return_value=records), \
                patch.object(server.core, "render_variant", return_value={"file": "result.mp4"}) as render:
            self.assertEqual(self.render(self.payload)[0], 400)
            render.assert_not_called()
            records[0]["videos"].append({"id": self.video.name, "resolution": "1920x1920", "fps": "60/1"})
            for zoom in [self.payload["zoom"], None]:
                self.assertEqual(self.render(self.payload | {"zoom": zoom}), (200, {"file": "result.mp4"}))
                self.assertEqual(render.call_args.args, (str(self.run),))
                self.assertEqual(render.call_args.kwargs["zoom"], zoom)
            self.assertEqual(len({call.kwargs["name"] for call in render.call_args_list}), 2)


if __name__ == "__main__":
    unittest.main()

    def test_gallery_contains_wizard(self):
        page = server.PAGE.read_text(encoding="utf-8")
        for element in ("newVideo", "wizard", "devices", "apps", "scenario", "saveBrief",
                        "launch", "record", "stop", "captureBar", "saved", "sidebar", "projectPage"):
            self.assertIn(f'id="{element}"', page)
        start = page.index('<dialog id="wizard">')
        dialog = page[start:page.index("</dialog>", start)]
        self.assertIn('id="newVideo"', page[:start])
        self.assertNotIn('id="captureBar"', dialog)
        self.assertIn('id="captureBar"', page[start:])

    def test_production_routes(self):
        with patch.object(server.production, "dispatch", return_value=[{"id": "dev"}]) as dispatch:
            status, body, _ = self.post("/api/production/devices", {})
        self.assertEqual((status, json.loads(body)), (200, [{"id": "dev"}]))
        dispatch.assert_called_once_with("devices", {})
        with patch.object(server.production, "dispatch", side_effect=ValueError("bad")):
            status, body, _ = self.post("/api/production/boot", {"device": "x"})
        self.assertEqual((status, json.loads(body)), (400, {"error": "bad"}))
        with patch.object(server.production, "dispatch", side_effect=RuntimeError("boom")):
            status, body, _ = self.post("/api/production/record", {"id": "x", "confirm": True})
        self.assertEqual(status, 500)
        self.assertEqual(self.post("/api/production/unknown", {})[0], 404)
        self.assertEqual(self.request("/api/production/status", "POST", "{}", Origin="http://evil",
                                      **{"Content-Type": "application/json"})[0], 403)

    def test_folders_locked_while_recording(self):
        with patch.object(server.capture, "status", return_value={"state": "recording"}):
            status, body, _ = self.post("/api/folders", {"runs": str(self.run)})
        self.assertEqual(status, 400)
        self.assertIn("запис", json.loads(body)["error"])
