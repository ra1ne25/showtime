#!/usr/bin/env python3
"""Loopback-only preview gallery and render API for Showtime Studio."""
from __future__ import annotations

import argparse
import http.client
import json
import mimetypes
import os
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
import webbrowser
from collections import OrderedDict
from fractions import Fraction
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import studio_core as core
import capture
import folders
import production
import workspace
from version import API, VERSION

PORT = int(os.environ.get("SHOWTIME_STUDIO_PORT", "8765"))
PAGE = Path(__file__).with_name("gallery.html")
HEALTH = {"ok": True, "studio": str(core.STUDIO), "api": API, "version": VERSION}
LOG_LIMIT = 2 * 1024 * 1024
ASSETS = {"/gallery.js": "text/javascript; charset=utf-8", "/gallery.css": "text/css; charset=utf-8"}
PRODUCTION_ACTIONS = ("devices", "apps", "boot", "projects", "create", "launch", "record", "status", "stop")
FAVICON = (b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="9" '
           b'fill="#c2f780"/><path d="M9 9v14l10-7zM21 9v14" stroke="#171c11" fill="#171c11" stroke-width="2"/></svg>')
RENDER_LOCK = threading.Lock()
SELECTION_LOCK = threading.Lock()
SELECTIONS = OrderedDict()
MAX_SELECTIONS = 20


def video_identity(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def select_video(data):
    if not isinstance(data, dict) or set(data) != {"path"} or not isinstance(data["path"], str):
        raise ValueError("Укажите путь к MP4")
    path = Path(data["path"])
    if not path.is_absolute() or path.suffix.lower() != ".mp4":
        raise ValueError("Укажите полный путь к MP4")
    try:
        path = path.resolve(strict=True)
        if path.suffix.lower() != ".mp4" or not path.is_file():
            raise ValueError("Выберите файл MP4")
        identity = video_identity(path.stat())
        info = core.probe_video(path)
    except (OSError, RuntimeError, subprocess.SubprocessError, StopIteration, KeyError, ValueError) as exc:
        raise ValueError("Не удалось открыть видео. Проверьте путь и формат MP4") from exc

    with SELECTION_LOCK:
        previous = SELECTIONS.pop(path, None)
        token = previous[0] if previous and previous[1] == identity else uuid.uuid4().hex
        SELECTIONS[path] = (token, identity)
        if len(SELECTIONS) > MAX_SELECTIONS:
            SELECTIONS.popitem(last=False)
    return {"path": str(path), "info": info, "url": f"/selected/{token}"}


def selected_video(token):
    with SELECTION_LOCK:
        for path, (key, identity) in SELECTIONS.items():
            if token == key:
                return path, identity
    raise FileNotFoundError("Видео не выбрано")


def browse(data):
    if not isinstance(data, dict) or set(data) != {"path"} or not isinstance(data["path"], str):
        raise ValueError("Введите путь к папке")
    directory = Path(data["path"]) if data["path"] else Path.home()
    if not directory.is_absolute():
        raise ValueError("Введите полный путь к папке")
    try:
        directory = directory.resolve(strict=True)
        entries = sorted((p for p in directory.iterdir() if not p.name.startswith(".")),
                         key=lambda p: p.name.casefold())
        children = [p for p in entries if p.is_dir()]
        videos = [p.name for p in entries if p.suffix.lower() == ".mp4" and not p.is_symlink() and p.is_file()]
    except (OSError, RuntimeError) as exc:
        raise ValueError(f"Не удалось открыть папку: {directory}") from exc

    def is_run(path):
        try:
            return (path / "run.json").is_file()
        except OSError:
            return False

    return {"path": str(directory), "parent": str(directory.parent) if directory.parent != directory else None,
            "folders": [p.name for p in children], "videos": videos, "run": is_run(directory),
            "projects": sum(is_run(p) for p in children)}


def render_request(data, *, output="mp4"):
    required = {"run", "zoom", "sound"}
    if output != "mp4":
        required.add("time")
    if not isinstance(data, dict) or set(data) - {"preset", "volume", "background", "master"} != required:
        raise ValueError("Expected " + ", ".join(sorted(required)))
    run_id, zoom, sound = data["run"], data["zoom"], data["sound"]
    if not isinstance(run_id, str) or not run_id or not isinstance(sound, bool):
        raise ValueError("Expected a run ID and a boolean sound flag")
    preset, volume = data.get("preset", "soft"), data.get("volume", 1.0)
    core.validate_sound(preset, volume)
    background = data.get("background")
    if output == "mp4" and background == "transparent":
        raise ValueError("Прозрачный фон доступен только при экспорте PNG")
    if background is not None and not isinstance(background, str):
        raise ValueError("Expected a color, gradient or image path")
    if zoom is not None:
        if not isinstance(zoom, dict) or set(zoom) - {"zoom", "focus"}:
            raise ValueError("Expected a zoom object with zoom and focus, or null")
        core.build_zoom_segments([], 1, zoom)  # Share camera parameter validation with CLI.
    run = next((r for r in core.list_runs() if r["run_id"] == run_id), None)
    master = data.get("master", "showtime.mp4")
    if not run or not isinstance(master, str) or Path(master).is_absolute():
        raise ValueError("Выберите проект и мастер из медиатеки")
    video = next((v for v in run["videos"] if v["id"] == master), None)
    if video is None:
        raise ValueError("Мастер не найден в проекте")
    directory = Path(run["dir"]).resolve()
    if core.runs_root() not in (directory, directory.parent) or directory.name != run_id:
        raise ValueError("Invalid run directory")
    source = (directory / master).resolve()
    if not source.is_relative_to(directory) or not source.is_file() or source.suffix.lower() != ".mp4":
        raise ValueError("Выберите MP4 из папки проекта")
    if background is not None and master != "showtime.mp4":
        raise ValueError("Для замены фона выберите showtime.mp4")
    if zoom is not None or background is not None:
        try:
            fps = Fraction(video.get("fps") or "0")
        except (ValueError, ZeroDivisionError):
            fps = 0
        if video.get("resolution") != f"{core.W}x{core.H}" or fps != core.FPS:
            raise ValueError(f"Для приближения и замены фона нужен мастер {core.W}×{core.H}, {core.FPS} кадров/с")
    if output != "mp4":
        seconds = data["time"]
        if type(seconds) not in (float, int) or not 0 <= seconds <= sys.float_info.max:
            raise ValueError("Укажите время кадра в секундах")
        render_frame = core.export_png if output == "png" else core.preview_frame
        return render_frame(source, float(seconds), zoom, background)
    name = time.strftime("studio-%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:12]
    return core.render_variant(str(directory), master=master, name=name, zoom=zoom, sound=sound,
                               preset=preset, volume=volume, background=background)


class Handler(BaseHTTPRequestHandler):
    server_version = f"showtime-studio/{VERSION}"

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
        action = None
        space = None
        if self.path.startswith("/api/production/"):
            action = self.path.removeprefix("/api/production/")
            if action not in PRODUCTION_ACTIONS:
                return self._json(404, {"error": "Unknown endpoint"})
        elif self.path.startswith("/api/workspace/"):
            space = self.path.removeprefix("/api/workspace/")
            if space not in workspace.ACTIONS:
                return self._json(404, {"error": "Unknown endpoint"})
        elif self.path not in ("/api/render", "/api/preview", "/api/png", "/api/folders", "/api/choose",
                               "/api/browse", "/api/select-video"):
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
            if data == {"video": True}:
                command = 'choose file of type {"public.mpeg-4"}'
            elif data == {"image": True}:
                command = 'choose file of type {"public.png", "public.jpeg"}'
            else:
                command = "choose folder"
            result = subprocess.run(["osascript", "-e", f"POSIX path of ({command})"],
                                    capture_output=True, text=True)
            return self._json(200, {"path": result.stdout.strip() if not result.returncode else None})
        try:
            if action is not None:
                return self._json(200, production.dispatch(action, data))
            if space is not None:
                return self._json(200, workspace.dispatch(space, data))
            if self.path == "/api/select-video":
                return self._json(200, select_video(data))
            if self.path == "/api/browse":
                return self._json(200, browse(data))
            if self.path in ("/api/preview", "/api/png"):
                output = self.path.removeprefix("/api/")
                image = render_request(data, output=output)
                png = output == "png" or data.get("background") == "transparent"
                return self._send(200, image, "image/png" if png else "image/jpeg")
            if not RENDER_LOCK.acquire(blocking=False):
                return self._json(409, {"error": "Render already in progress"})
            try:
                if self.path == "/api/folders":
                    if not isinstance(data, dict) or set(data) - {"runs", "exports"}:
                        raise ValueError("Expected runs or exports")
                    if capture.status()["state"] in ("recording", "finishing"):
                        raise ValueError("Не меняйте папки во время записи черновика")
                    result = folders.set_folders(**data)
                else:
                    result = render_request(data)
            finally:
                RENDER_LOCK.release()
            self._json(200, result)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except (ValueError, FileNotFoundError) as exc:
            self._json(400, {"error": str(exc)})
        except Exception as exc:
            self._json(500, {"error": str(exc)})

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        try:
            self._get()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:
            try:
                self._json(500, {"error": str(exc)})
            except OSError:
                pass

    def _get(self):
        if not self._local():
            return self._json(403, {"error": "Use the local Studio origin"})
        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        if path in ("/", "/index.html"):
            self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
        elif path == "/favicon.ico":
            self._send(200, FAVICON, "image/svg+xml")
        elif path in ASSETS:
            try:
                body = PAGE.with_name(path[1:]).read_bytes()
            except FileNotFoundError:
                return self._send(404, b"not found")
            self._send(200, body, ASSETS[path])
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
        elif path == "/media" or path.startswith("/selected/"):
            try:
                identity = None
                if path.startswith("/selected/"):
                    file_path, identity = selected_video(path.removeprefix("/selected/"))
                else:
                    value = urllib.parse.parse_qs(parsed.query).get("p", [""])[0]
                    file_path = Path(value).resolve(strict=True)
                    roots = (core.runs_root(), core.exports_root())
                    if not any(file_path.is_relative_to(root.resolve()) for root in roots):
                        return self._send(404, b"not found")
                if file_path.suffix.lower() not in (".mp4", ".png", ".jpg", ".jpeg", ".gif") or not file_path.is_file():
                    return self._send(404, b"not found")
                with file_path.open("rb") as stream:
                    if identity is not None and video_identity(os.fstat(stream.fileno())) != identity:
                        return self._send(404, b"not found")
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
    try:
        if log.stat().st_size > LOG_LIMIT:
            log.replace(log.with_suffix(".log.old"))
    except OSError:
        pass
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
    parser.add_argument("--version", action="version", version=f"showtime-studio {VERSION}")
    args = parser.parse_args()
    httpd = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    stopping = threading.Event()

    def request_stop(_signum=None, _frame=None):
        if stopping.is_set():
            return
        stopping.set()
        threading.Thread(target=httpd.shutdown, daemon=True).start()

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    try:
        url = f"http://127.0.0.1:{httpd.server_port}/"
        print(f"showtime studio UI: {url}", flush=True)
        if args.open:
            webbrowser.open(url)
        httpd.serve_forever()
    finally:
        try:
            capture.shutdown()
        finally:
            httpd.server_close()


if __name__ == "__main__":
    main()
