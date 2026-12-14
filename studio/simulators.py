"""Local iOS Simulator inventory. Only boot() can start a device."""
from __future__ import annotations

import json
import re
import subprocess
import sys

_XCODE_HELP = (
    "Для симуляторов iOS нужен Mac с Xcode. Установите Xcode, откройте его "
    "и выберите Xcode в Settings → Locations → Command Line Tools."
)
_RUNTIME = re.compile(r"com\.apple\.CoreSimulator\.SimRuntime\.iOS-(\d+(?:-\d+)*)(?:-([A-Za-z].*))?")


def _run(*command: str, data: bytes | None = None, timeout: int = 15) -> bytes:
    if sys.platform != "darwin":
        raise RuntimeError(_XCODE_HELP)
    try:
        result = subprocess.run(command, input=data, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(f"Симулятор не ответил за {timeout} с. Проверьте Simulator и обновите список.") from exc
    except OSError as exc:
        raise RuntimeError(_XCODE_HELP) from exc
    if result.returncode:
        message = result.stderr.decode("utf-8", "replace").strip()
        if "xcrun:" in message or "developer path" in message or "xcode-select:" in message:
            raise RuntimeError(_XCODE_HELP)
        detail = message.splitlines()[-1][:300] if message else f"код {result.returncode}"
        raise RuntimeError(f"Не удалось выполнить {command[0]} {command[1]}. {detail}")
    return result.stdout


def _object(raw: bytes) -> dict:
    try:
        result = json.loads(raw)
    except ValueError as exc:
        raise RuntimeError("Не удалось прочитать ответ симулятора iOS.") from exc
    if not isinstance(result, dict):
        raise RuntimeError("Неожиданный формат ответа симулятора iOS.")
    return result


def devices() -> list[dict]:
    """List available iOS devices, keeping duplicate model names distinct by UDID."""
    groups = _object(_run("xcrun", "simctl", "list", "devices", "--json")).get("devices")
    if not isinstance(groups, dict):
        raise RuntimeError("Xcode не вернул список симуляторов.")
    result = []
    for key, rows in groups.items():
        match = _RUNTIME.fullmatch(key)
        if not match or not isinstance(rows, list):
            continue
        runtime = "iOS " + match[1].replace("-", ".")
        for row in rows:
            if not isinstance(row, dict) or not row.get("isAvailable"):
                continue
            if not all(isinstance(row.get(k), str) and row[k] for k in ("udid", "name", "state")):
                continue
            result.append({"id": row["udid"], "name": row["name"], "runtime": runtime, "state": row["state"]})
    return sorted(result, key=lambda item: item["state"] != "Booted")


def _device(device_id: str) -> dict:
    # Use a fresh inventory so an old selection cannot target a replacement by name.
    if isinstance(device_id, str) and device_id:
        for device in devices():
            if device["id"] == device_id:
                return device
    raise ValueError("Выберите доступный симулятор iOS и обновите список устройств.")


def apps(device_id: str) -> list[dict]:
    """List installed apps on a running device, with user apps first."""
    device = _device(device_id)
    if device["state"] != "Booted":
        raise ValueError("Сначала запустите выбранный симулятор и дождитесь загрузки.")
    # simctl listapps emits an OpenStep property list, which plistlib cannot read.
    raw = _run("xcrun", "simctl", "listapps", device["id"])
    records = _object(_run("plutil", "-convert", "json", "-o", "-", "-", data=raw))
    result = []
    for bundle_id, entry in records.items():
        if not bundle_id or not isinstance(entry, dict):
            continue
        if str(entry.get("IsHidden")).lower() in ("1", "true", "yes") or "hidden" in (entry.get("SBAppTags") or []):
            continue
        name = next((entry[key].strip() for key in ("CFBundleDisplayName", "CFBundleName", "CFBundleExecutable")
                     if isinstance(entry.get(key), str) and entry[key].strip()), bundle_id)
        result.append({"id": bundle_id, "name": name})
    return sorted(result, key=lambda app: (records[app["id"]].get("ApplicationType") != "User",
                                           app["name"].casefold(), app["id"]))


def boot(device_id: str) -> dict:
    """Start only the explicitly selected simulator and wait for SpringBoard."""
    device = _device(device_id)
    if device["state"] == "Booted":
        return device
    if device["state"] != "Shutdown":
        raise ValueError("Симулятор меняет состояние. Дождитесь завершения и обновите список.")
    _run("xcrun", "simctl", "bootstatus", device["id"], "-b", timeout=120)
    current = _device(device_id)
    if current["state"] != "Booted":
        raise RuntimeError("Симулятор ещё не загрузился. Обновите список устройств.")
    return current
