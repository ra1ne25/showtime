"""Regression tests for Studio's stdio transport and tool contracts."""
import io
import json
import sys
import unittest
import tempfile
from pathlib import Path
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

import mcp_server as mcp


def request(method, **params):
    return {"jsonrpc": "2.0", "id": 0, "method": method, "params": params}


def invoke(name, arguments):
    with patch.object(mcp, "send") as send:
        mcp.handle(request("tools/call", name=name, arguments=arguments))
        send.assert_called_once()
        return send.call_args.args[0]


class ProtocolTest(unittest.TestCase):
    def test_stream_recovers_and_ignores_notifications(self):
        lines = ["{", "[]", "null", json.dumps({"jsonrpc": "2.0", "method": "tools/call",
                 "params": {"name": "preview_url"}}), json.dumps(request("ping"))]
        with patch("sys.stdin", io.StringIO("\n".join(lines))), patch("sys.stdout", io.StringIO()) as out, \
                patch("server.ensure_server") as start:
            mcp.main()
        start.assert_not_called()
        responses = list(map(json.loads, out.getvalue().splitlines()))
        self.assertEqual([r["error"]["code"] for r in responses[:-1]], [-32700, -32600, -32600])
        self.assertEqual(responses[-1], {"jsonrpc": "2.0", "id": 0, "result": {}})

    def test_doctor_without_renderer(self):
        doctor = Mock()
        doctor.check.return_value = {"ok": False, "checks": [{"name": "numpy", "ok": False}]}
        with patch.dict(sys.modules, {"doctor": doctor, "studio_core": None, "server": None,
                                      "numpy": None, "PIL": None}):
            result = invoke("doctor", {})["result"]
            self.assertEqual(result["structuredContent"], doctor.check.return_value)
            self.assertFalse(result["isError"])
            doctor.check.assert_called_once_with()

    def test_negotiation(self):
        for version in [*mcp.SUPPORTED_PROTOCOLS, "unsupported"]:
            with patch.object(mcp, "send") as send:
                mcp.handle(request("initialize", protocolVersion=version))
            expected = version if version != "unsupported" else mcp.SUPPORTED_PROTOCOLS[0]
            self.assertEqual(send.call_args.args[0]["result"]["protocolVersion"], expected)

    def test_invalid_arguments_never_execute(self):
        with patch.object(mcp, "call_tool") as execute:
            for args in [None, [], {}, {"run": " "}, {"run": "a", "sound": "false"},
                         {"run": "a", "unknown": True}, {"run": "a", "zoom": 0},
                         {"run": "a", "preset": "bad"}, {"run": "a", "volume": True},
                         {"run": "a", "volume": 1.01}, {"run": "a", "volume": -0.1},
                         *({"run": "a", "zoom": z} for z in [
                             {"zoom": True}, {"zoom": 5}, {"focus": "bad"}, {"hold": -1},
                             {"out": float("nan")}, {"typo": 1}])]:
                with self.subTest(args=args):
                    self.assertEqual(invoke("render_variant", args)["error"]["code"], -32602)
            self.assertEqual(invoke("unknown", {})["error"]["code"], -32602)
            execute.assert_not_called()

    def test_default_zoom_and_media_url(self):
        path = "/tmp/тест + #&.mp4"
        with patch("server.ensure_server", return_value="http://localhost/"), \
                patch("studio_core.render_variant", return_value={"file": path}) as render:
            for zoom in [True, {}]:
                result = invoke("render_variant", {"run": "demo", "zoom": zoom})["result"]
                self.assertEqual(render.call_args.args[3], {"zoom": 1.42})
                url = result["structuredContent"]["preview_media"]
                gallery = result["structuredContent"]["gallery_url"]
                self.assertTrue(gallery.startswith("http://localhost/?video=%2F"))
                self.assertEqual(parse_qs(urlsplit(gallery).query), {"video": [path]})
                self.assertEqual(parse_qs(urlsplit(url).query), {"p": [path]})
                self.assertEqual(json.loads(result["content"][0]["text"]), result["structuredContent"])

    def test_sound_options(self):
        with patch("server.ensure_server", return_value="http://localhost/"), \
                patch("studio_core.render_variant", return_value={"file": "ok.mp4"}) as render:
            for options in [{}, {"preset": "minimal", "volume": 0}, {"preset": "ui-click", "volume": 0.7}]:
                result = invoke("render_variant", {"run": "demo", "sound": True, **options})["result"]
                self.assertFalse(result["isError"])
                self.assertEqual(render.call_args.kwargs, {
                    "sound": True, "preset": "soft", "volume": 1.0, "background": None, "audit": True, **options})

    def test_png_export(self):
        with tempfile.TemporaryDirectory() as folder:
            run = (Path(folder) / "demo").resolve()
            run.mkdir()
            (run / "run.json").write_text("{}")
            with patch("studio_core.exports_root", return_value=Path(folder) / "out"), \
                    patch("studio_core.export_png", return_value=b"png") as png:
                for bg in ["transparent", "#102030:#445566@35"]:
                    result = invoke("export_png", {"run": str(run), "time": 1, "background": bg})
                    file = Path(result["result"]["structuredContent"]["file"])
                    self.assertEqual(file.read_bytes(), b"png")
                    png.assert_called_with(run / "showtime.mp4", 1, None, bg)
                self.assertIn("error", invoke("export_png", {"run": "demo", "time": -1}))

    def test_background_options(self):
        with patch("server.ensure_server", return_value="http://localhost/"), \
                patch("studio_core.render_variant", return_value={"file": "ok.mp4"}) as render:
            for value in ["#abc", "#ffffff:blue", "#ffffff:#000000@bad", "image.png", "/tmp/image.gif", False]:
                response = invoke("render_variant", {"run": "demo", "background": value})
                self.assertEqual(response["error"]["code"], -32602)
            render.assert_not_called()
            for value in ["#A0b1c2", "#102030:#ffffff", "#123456:#ffffff@135", "/tmp/My image.PNG", "/tmp/a.JPEG", "/tmp/a.jpg"]:
                response = invoke("render_variant", {"run": "demo", "background": value})
                self.assertFalse(response["result"]["isError"])
                self.assertEqual(render.call_args.kwargs["background"], value)

    def test_folders_without_renderer(self):
        folders = Mock()
        root = str(Path(__file__).resolve().parent)
        current = {"runs": root, "exports": root}
        folders.get_folders.return_value = folders.set_folders.return_value = current
        with patch.dict(sys.modules, {"folders": folders, "studio_core": None, "server": None}):
            self.assertEqual(invoke("get_folders", {})["result"]["structuredContent"], current)
            self.assertEqual(invoke("set_folders", {})["error"]["code"], -32602)
            for bad in [".", str(Path(__file__).resolve()), str(Path(__file__).resolve() / "missing")]:
                self.assertTrue(invoke("set_folders", {"runs": root, "exports": bad})["result"]["isError"])
            folders.set_folders.assert_not_called()
            for args in [{"runs": root}, {"exports": root}, current]:
                self.assertEqual(invoke("set_folders", args)["result"]["structuredContent"], current)
                folders.set_folders.assert_called_with(**args)

    def test_gallery_failure_preserves_export(self):
        with patch("server.ensure_server", side_effect=OSError("busy")), \
                patch("studio_core.render_variant", return_value={"file": "ok.mp4"}):
            result = invoke("render_variant", {"run": "demo"})["result"]
            self.assertFalse(result["isError"])
            self.assertEqual(result["structuredContent"]["file"], "ok.mp4")
            self.assertEqual(result["structuredContent"]["preview_error"], "busy")
            self.assertTrue(invoke("preview_url", {})["result"]["isError"])


if __name__ == "__main__":
    unittest.main()
