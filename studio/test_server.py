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
            records[0]["videos"].append({"id": self.video.name})
            for zoom in [self.payload["zoom"], None]:
                self.assertEqual(self.render(self.payload | {"zoom": zoom}), (200, {"file": "result.mp4"}))
                self.assertEqual(render.call_args.args, (str(self.run),))
                self.assertEqual(render.call_args.kwargs["zoom"], zoom)
            self.assertEqual(len({call.kwargs["name"] for call in render.call_args_list}), 2)


if __name__ == "__main__":
    unittest.main()
