"""Regression tests for Studio's stdio transport and tool contracts."""
import io
import json
import sys
import unittest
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
