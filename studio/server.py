#!/usr/bin/env python3
"""Loopback-only preview gallery and render API for Showtime Studio."""
from __future__ import annotations

import argparse
import http.client
import json
import mimetypes
import os
import re
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import studio_core as core
import folders

PORT = int(os.environ.get("SHOWTIME_STUDIO_PORT", "8765"))
PAGE = Path(__file__).with_name("gallery.html")
HEALTH = {"ok": True, "studio": str(core.STUDIO), "api": 3}
RENDER_LOCK = threading.Lock()


def render_request(data):
    if not isinstance(data, dict) or set(data) - {"preset", "volume", "background"} != {"run", "zoom", "sound"}:
        raise ValueError("Expected run, zoom and sound")
    run_id, zoom, sound = data["run"], data["zoom"], data["sound"]
    if not isinstance(run_id, str) or not run_id or not isinstance(sound, bool):
        raise ValueError("Expected a run ID and a boolean sound flag")
    preset, volume = data.get("preset", "soft"), data.get("volume", 1.0)
    core.validate_sound(preset, volume)
    background = data.get("background")
    if background is not None and not isinstance(background, str):
        raise ValueError("Expected a color, gradient or image path")
    if zoom is not None:
        if not isinstance(zoom, dict) or set(zoom) - {"zoom", "focus"}:
            raise ValueError("Expected a zoom object with zoom and focus, or null")
        core.build_zoom_segments([], 1, zoom)  # Share camera parameter validation with CLI.
    run = next((r for r in core.list_runs() if r["run_id"] == run_id), None)
    if not run or not any(v["id"] == "showtime.mp4" for v in run["videos"]):
        raise ValueError("Run with a showtime.mp4 master not found")
    directory = Path(run["dir"]).resolve()
    if core.runs_root() not in (directory, directory.parent) or directory.name != run_id:
        raise ValueError("Invalid run directory")
    name = time.strftime("studio-%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:12]
    return core.render_variant(str(directory), name=name, zoom=zoom, sound=sound,
                               preset=preset, volume=volume, background=background)


class Handler(BaseHTTPRequestHandler):
    server_version = "showtime-studio/0.2"

    def log_message(self, fmt, *args):
        pass

    def end_headers(self):
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def _send(self, code, body=b"", ctype="text/plain; charset=utf-8"):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status, value):
        self._send(status, json.dumps(value, ensure_ascii=False).encode(), "application/json")

    def _local(self):
        port = self.server.server_port
        host = self.headers.get("Host")
        if host not in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return False
        origin = self.headers.get("Origin")
        return origin == f"http://{host}" or (origin is None and self.command != "POST")

    def do_POST(self):
        if not self._local():
            return self._json(403, {"error": "Use the local Studio origin"})
        if self.path not in ("/api/render", "/api/folders", "/api/choose"):
            return self._json(404, {"error": "Unknown endpoint"})
        if self.headers.get_content_type() != "application/json":
            return self._json(415, {"error": "Expected application/json"})
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 8192:
                return self._json(413, {"error": "Expected 1–8192 bytes"})
            data = json.loads(self.rfile.read(size))
        except (ValueError, RecursionError):
            return self._json(400, {"error": "Invalid JSON"})
        if self.path == "/api/choose":
            if sys.platform != "darwin":
                return self._json(400, {"error": "Введите полный путь вручную"})
            command = "choose file of type {\"public.png\", \"public.jpeg\"}" if data == {"image": True} else "choose folder"
            result = subprocess.run(["osascript", "-e", f"POSIX path of ({command})"],
                                    capture_output=True, text=True)
            return self._json(200, {"path": result.stdout.strip() if not result.returncode else None})
        if not RENDER_LOCK.acquire(blocking=False):
            return self._json(409, {"error": "Render already in progress"})
        try:
            if self.path == "/api/folders":
                if not isinstance(data, dict) or set(data) - {"runs", "exports"}:
                    raise ValueError("Expected runs or exports")
                return self._json(200, folders.set_folders(**data))
            recipe = render_request(data)
        except ValueError as exc:
            return self._json(400, {"error": str(exc)})
        except Exception as exc:
            return self._json(500, {"error": str(exc)})
        finally:
            RENDER_LOCK.release()
        self._json(200, recipe)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if not self._local():
            return self._json(403, {"error": "Use the local Studio origin"})
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        if path in ("/", "/index.html"):
            self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        elif path == "/api/folders":
            self._json(200, {**folders.get_folders(), "picker": sys.platform == "darwin"})
        elif path == "/api/sound":
            args = urllib.parse.parse_qs(parsed.query)
            try:
                preset = args.get("preset", ["soft"])[0]
                volume = float(args.get("volume", ["1"])[0])
                zoom = {"hold": 0.4} if args.get("zoom") != ["0"] else None
                wav = core.synth_soundtrack(1.8, [{"time": 0.6}], zoom, preset, volume)
                self._send(200, wav, "audio/wav")
            except ValueError as exc:
                self._json(400, {"error": str(exc)})
        elif path == "/api/works":
            self._json(200, {"runs": core.list_runs(), "exports": core.list_exports()})
        elif path == "/api/health":
            self._json(200, HEALTH)
        elif path == "/api/doctor":
            import doctor
            self._json(200, doctor.check())
        elif path == "/media":
            value = urllib.parse.parse_qs(parsed.query).get("p", [""])[0]
            try:
                file_path = Path(value).resolve(strict=True)
                roots = (core.runs_root(), core.exports_root())
                if not any(file_path.is_relative_to(root.resolve()) for root in roots):
                    return self._send(404, b"not found")
                if file_path.suffix.lower() not in (".mp4", ".png", ".jpg", ".jpeg", ".gif") or not file_path.is_file():
                    return self._send(404, b"not found")
                with file_path.open("rb") as stream:
                    self._stream_file(stream)
            except (BrokenPipeError, ConnectionResetError):
                pass
            except (OSError, RuntimeError, ValueError):
                self._send(404, b"not found")
        else:
            self._send(404, b"not found")

    def _stream_file(self, stream):
        size = os.fstat(stream.fileno()).st_size
        start, end = 0, size - 1
        requested = self.headers.get("Range")
        if requested is not None:
            match = re.fullmatch(r"bytes=([0-9]{0,20})-([0-9]{0,20})", requested)
            if match:
                first, last = match.groups()
                if first:
                    start = int(first)
                    if last:
                        end = min(end, int(last))
                else:
                    start = max(0, size - int(last or 0))
            if not match or start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        remaining = end - start + 1
        self.send_header("Content-Type", mimetypes.guess_type(stream.name)[0] or "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(remaining))
        self.end_headers()
        if self.command == "HEAD":
            return
        stream.seek(start)
        while remaining:
            chunk = stream.read(min(1 << 20, remaining))
            if not chunk:
                break
            self.wfile.write(chunk)
            remaining -= len(chunk)


def healthy(port: int) -> bool:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=0.5)
    try:
        connection.request("GET", "/api/health")
        response = connection.getresponse()
        if response.status == 200 and json.loads(response.read(4096)) == HEALTH:
            return True
    except ConnectionRefusedError:
        return False
    except (OSError, ValueError, http.client.HTTPException):
        pass
    finally:
        connection.close()
    raise OSError(f"Port {port} is occupied. Stop the old server or change SHOWTIME_STUDIO_PORT.")


def ensure_server(port: int = PORT) -> str:
    url = f"http://127.0.0.1:{port}/"
    if healthy(port):
        return url
    log = core.STUDIO / "server.log"
    with log.open("ab") as output:
        process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--port", str(port)],
                                   stdout=output, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                   start_new_session=True, cwd=str(core.STUDIO))
    for _ in range(60):
        time.sleep(0.1)
        if healthy(port):
            return url
        if process.poll() is not None:
            break
    raise OSError(f"Studio failed to start. See {log}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--open", action="store_true")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as httpd:
        url = f"http://127.0.0.1:{httpd.server_port}/"
        print(f"showtime studio UI: {url}", flush=True)
        if args.open:
            webbrowser.open(url)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
