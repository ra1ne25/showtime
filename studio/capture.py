"""One local, manually started Simulator draft. Never edits showtime manifests."""
from __future__ import annotations

import atexit
from pathlib import Path
import signal
import subprocess
import tempfile
import threading
import time
import uuid


MIN_FRAMES = 2


def _publish(partial: Path, output: Path) -> None:
    """Make the finished draft visible without overwriting anything."""
    try:
        output.hardlink_to(partial)
    except OSError:
        # Some volumes (exFAT, network shares) have no hard links. The name is a fresh UUID.
        if output.exists():
            raise
        partial.rename(output)


def _check_video(path: Path) -> None:
    if not path.is_file() or path.stat().st_size == 0:
        raise RuntimeError("Симулятор не сохранил видео")
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-count_packets", "-show_entries",
         "stream=codec_name,nb_read_packets", "-of", "csv=p=0", str(path)],
        timeout=30, capture_output=True, text=True,
    )
    codec, _, packets = probe.stdout.strip().partition(",")
    if probe.returncode or codec != "h264":
        raise RuntimeError("Не удалось проверить черновик H.264")
    # simctl needs a moment after start; a stop in the first seconds can leave a single frame.
    if packets.isdigit() and int(packets) < MIN_FRAMES:
        raise RuntimeError("Запись слишком короткая: симулятор не успел сохранить кадры. "
                           "Записывайте не меньше 3 секунд")


def _finish(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.send_signal(signal.SIGINT)
    try:
        code = process.wait(timeout=12)
    except subprocess.TimeoutExpired:
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        raise RuntimeError("Симулятор не завершил запись вовремя") from None
    if code:
        raise RuntimeError(f"Ошибка simctl (код {code})")


class _Recorder:
    def __init__(self):
        self.lock = threading.Lock()
        self.request = threading.Event()
        self.worker = None
        self.state = "idle"
        self.file = None
        self.error = None
        self.started = 0.0
        self.elapsed = 0.0
        self.closing = False

    def _snapshot(self):
        elapsed = time.monotonic() - self.started if self.state == "recording" else self.elapsed
        return {"state": self.state, "file": self.file, "error": self.error, "elapsed": round(elapsed, 2)}

    def status(self) -> dict:
        with self.lock:
            return self._snapshot()

    def start(self, device: str, directory: Path, duration: int) -> dict:
        if not isinstance(device, str) or not device.strip() or device.startswith("-"):
            raise ValueError("Выберите симулятор")
        if type(duration) is not int or duration < 1:
            raise ValueError("Укажите длительность в целых секундах")
        directory = directory.resolve()
        if not directory.is_dir():
            raise ValueError("Папка записи не найдена")
        with self.lock:
            if self.closing or self.state in ("recording", "finishing"):
                raise RuntimeError("Дождитесь завершения текущей записи")
            output = directory / f"draft-{uuid.uuid4().hex}.mp4"
            # Keep the partial file out of gallery scans until simctl closes the container.
            partial = directory / ("." + output.name)
            self.elapsed = 0.0
            self.error = self.file = None
            self.request.clear()
            log = None
            process = None
            try:
                log = tempfile.TemporaryFile()
                process = subprocess.Popen(
                    ["xcrun", "simctl", "io", device, "recordVideo", "--codec=h264", str(partial)],
                    stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT, start_new_session=True,
                )
                self.started = time.monotonic()
                self.file = str(output)
                self.state = "recording"
                thread = threading.Thread(target=self._watch, args=(process, log, partial, output, duration),
                                          name="studio-capture", daemon=True)
                thread.start()
                self.worker = thread
            except (OSError, ValueError, RuntimeError) as exc:
                self.state, self.file, self.error = "error", None, str(exc)
                if log is not None:
                    log.close()
                if process is not None:
                    try:
                        _finish(process)
                    finally:
                        partial.unlink(missing_ok=True)
            return self._snapshot()

    def _stop(self):
        if self.state == "recording":
            self.elapsed = time.monotonic() - self.started
            self.state = "finishing"
            self.request.set()

    def stop(self) -> dict:
        with self.lock:
            self._stop()
            return self._snapshot()

    def shutdown(self):
        with self.lock:
            self.closing = True
            self._stop()
            worker = self.worker
        if worker:
            worker.join()

    def _watch(self, process, log, partial, output, duration):
        error = None
        try:
            deadline = self.started + duration
            while process.poll() is None:
                remaining = deadline - time.monotonic()
                if remaining <= 0 or self.request.wait(min(0.25, remaining)):
                    break
            self.stop()
            _finish(process)
            _check_video(partial)
            # Publish without overwriting any existing file.
            _publish(partial, output)
        except Exception as exc:
            error = str(exc)
            log.seek(0, 2)
            log.seek(max(0, log.tell() - 512))
            detail = log.read().decode(errors="replace").strip()
            if detail:
                error += " · " + detail
        finally:
            log.close()
            try:
                partial.unlink(missing_ok=True)
            except OSError as exc:
                error = str(exc)
            with self.lock:
                self.state = "error" if error else "ready"
                self.error = error
                if error:
                    self.file = None


_recorder = _Recorder()
start = _recorder.start
status = _recorder.status
stop = _recorder.stop
shutdown = _recorder.shutdown
atexit.register(shutdown)
