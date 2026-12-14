"""Browser actions for planning a video and making manual simulator drafts."""
from pathlib import Path
import subprocess
import threading

import capture
import projects
import simulators

lock = threading.Lock()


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
            for args in (["open", "-a", "Simulator", "--args", "-CurrentDeviceUDID", device],
                         ["xcrun", "simctl", "launch", device, bundle]):
                result = subprocess.run(args, capture_output=True, text=True, timeout=30)
                if result.returncode:
                    raise ValueError(result.stderr.strip() or "Не удалось открыть приложение")
            return {"launched": True}
        if data.get("confirm") is not True:
            raise ValueError("Подтвердите запись экрана симулятора")
        return capture.start(device, Path(project["path"]), brief["duration"])
