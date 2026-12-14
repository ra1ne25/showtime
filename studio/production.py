"""Browser actions for planning a video and making manual simulator drafts."""
from pathlib import Path
import subprocess
import threading

import capture
import projects
import simulators

lock = threading.Lock()


def _run(command, timeout=30):
    try:
        return subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    except OSError as exc:
        raise ValueError(f"Не удалось выполнить {command[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"Команда {command[0]} не ответила за {timeout} с") from exc


def _developer_dir() -> Path | None:
    try:
        result = _run(["xcode-select", "-p"], 10)
    except (ValueError, RuntimeError):
        return None
    if result.returncode or not result.stdout.strip():
        return None
    return Path(result.stdout.strip())


def simulator_app() -> str | None:
    """Locate Simulator.app belonging to the active Xcode (Xcode 26 and earlier)."""
    developer = _developer_dir()
    if developer is None:
        return None
    candidate = developer / "Applications" / "Simulator.app"
    return str(candidate) if candidate.is_dir() else None


def device_hub_app() -> str | None:
    """Locate DeviceHub.app belonging to the active Xcode (Xcode 27 replaces Simulator.app)."""
    developer = _developer_dir()
    if developer is None:
        return None
    for candidate in (developer / "Applications" / "DeviceHub.app",
                      developer / ".." / "Applications" / "DeviceHub.app"):
        if candidate.is_dir():
            return str(candidate.resolve())
    return None


def window_command(device: str) -> list[str] | None:
    """Command that brings the selected UDID to the front in Simulator or Device Hub."""
    app = simulator_app()
    if app:
        return ["open", "-a", app, "--args", "-CurrentDeviceUDID", device]
    if device_hub_app():
        # Xcode 27 deep link documented by Expo CLI and Device Hub usage.
        return ["open", f"devices://device/open?id={device}"]
    return None


def open_window(device: str) -> bool:
    """Show the simulator window for the selected UDID (Simulator.app or Xcode 27 Device Hub)."""
    command = window_command(device)
    if not command:
        return False
    result = _run(command)
    if result.returncode:
        raise ValueError(result.stderr.strip() or "Не удалось открыть окно симулятора")
    return True


def launch_app(device: str, bundle: str) -> dict:
    """Open the simulator window if possible, launch the app and confirm it is running."""
    window = open_window(device)
    result = _run(["xcrun", "simctl", "launch", device, bundle])
    if result.returncode:
        raise ValueError(result.stderr.strip() or "Не удалось запустить приложение на симуляторе")
    # simctl launch prints "<bundle>: <pid>"; require a pid in stdout.
    stdout = result.stdout or ""
    if ":" not in stdout or not stdout.rsplit(":", 1)[1].strip():
        raise ValueError("Симулятор не подтвердил запуск приложения")
    check = _run(["xcrun", "simctl", "spawn", device, "launchctl", "list"])
    if check.returncode or f"UIKitApplication:{bundle}" not in (check.stdout or ""):
        raise ValueError("Приложение не запустилось на выбранном симуляторе")
    return {"launched": True, "window": window}


def dispatch(action, data):
    if not isinstance(data, dict):
        raise ValueError("Ожидаются настройки проекта")
    if action == "devices":
        return simulators.devices()
    if action == "apps":
        return simulators.apps(data.get("device"))
    if action == "boot":
        return simulators.boot(data.get("device"))
    if action == "projects":
        return projects.list_projects()
    if action == "create":
        return projects.create(data)
    if action == "status":
        return capture.status()
    if action == "stop":
        return capture.stop()
    if action not in ("launch", "record"):
        raise ValueError("Неизвестное действие")
    with lock:
        if capture.status()["state"] in ("recording", "finishing"):
            raise ValueError("Сначала завершите текущую запись")
        project = projects.get(data.get("id"))
        brief = project["brief"]
        device, bundle = brief["device"], brief["app"]
        if not any(app["id"] == bundle for app in simulators.apps(device)):
            raise ValueError("Приложение больше не установлено на этом симуляторе")
        if action == "launch":
            return launch_app(device, bundle)
        if data.get("confirm") is not True:
            raise ValueError("Подтвердите запись экрана симулятора")
        return capture.start(device, Path(project["path"]), brief["duration"])
