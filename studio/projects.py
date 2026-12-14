"""Create planning-only Showtime runs from Studio briefs. No recording or approvals."""
from __future__ import annotations

import json
import subprocess
import tempfile
import time
import uuid
from pathlib import Path

import folders
import simulators

SHOWTIME = Path(__file__).resolve().parents[1]
BRIEF = "studio-brief.json"
REQUIRED = {"title", "scenario", "device", "app", "layout", "duration"}
OPTIONAL = {"app_path", "data_policy"}
DATA_POLICIES = ("demo", "current", "ask")


def _root() -> Path:
    return Path(folders.get_folders()["runs"]).resolve()


def _read(path: Path) -> dict:
    brief = path / BRIEF
    if path.is_symlink() or brief.is_symlink() or not (path / "run.json").is_file() or not brief.is_file():
        raise FileNotFoundError("Studio project not found")
    data = json.loads(brief.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not REQUIRED <= data.keys():
        raise ValueError("Invalid Studio brief")
    return {"id": path.name, "path": str(path), "brief": data}


def get(project_id: str) -> dict:
    if (not isinstance(project_id, str) or not project_id or project_id.startswith(".")
            or Path(project_id).name != project_id or "\\" in project_id):
        raise ValueError("Invalid project ID")
    root = _root()
    if (root / "run.json").is_file():
        if root.name != project_id:
            raise FileNotFoundError("Studio project not found")
        return _read(root)
    return _read(root / project_id)


def list_projects() -> list[dict]:
    root = _root()
    if not root.is_dir():
        return []
    paths = [root] if (root / "run.json").is_file() else sorted(root.iterdir(), reverse=True)
    projects = []
    for path in paths:
        if path.name.startswith("."):
            continue
        try:
            projects.append(_read(path))
        except (OSError, ValueError):
            # An old run or an incomplete brief must not hide the rest of the library.
            continue
    return projects


def _command(args: list[str]) -> str:
    try:
        return subprocess.run(args, check=True, capture_output=True, text=True, timeout=30).stdout.strip()
    except subprocess.CalledProcessError as exc:
        raise ValueError(exc.stderr.strip() or "Showtime command failed") from exc
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Showtime command timed out") from exc


def _run(directory: Path, command: str, *args: str) -> None:
    python = SHOWTIME / ".venv/bin/python"
    if not python.is_file():
        raise ValueError("Install the upstream Showtime environment following docs/install.md")
    _command([str(python), "-B", str(SHOWTIME / "scripts/showtime_run.py"), command,
              "--run-dir", str(directory), *args])


def _brief(data: dict) -> dict:
    if not isinstance(data, dict) or not REQUIRED <= data.keys() <= REQUIRED | OPTIONAL:
        raise ValueError("Expected title, scenario, device, app, layout, duration and optional app_path, data_policy")
    for key in REQUIRED - {"duration"}:
        if not isinstance(data[key], str) or not data[key].strip():
            raise ValueError(f"Missing {key}")
    if data["layout"] not in ("full", "crop-top", "crop-bottom"):
        raise ValueError("Choose full, crop-top or crop-bottom")
    if "data_policy" in data and data["data_policy"] not in DATA_POLICIES:
        raise ValueError("data_policy must be demo, current or ask")
    if type(data["duration"]) is not int or not 5 <= data["duration"] <= 180:
        raise ValueError("Duration must be a whole number between 5 and 180 seconds")
    device = next((d for d in simulators.devices() if d["id"] == data["device"]), None)
    if device is None:
        raise ValueError("Selected simulator is no longer available")
    app = next((a for a in simulators.apps(device["id"]) if a["id"] == data["app"]), None)
    if app is None:
        raise ValueError("Selected app is not installed on this simulator")
    supplied = data.get("app_path")
    if supplied is not None and not isinstance(supplied, str):
        raise ValueError("Expected a project directory")
    project = (supplied or "").strip()
    location = project or app.get("path") or _command([
        "xcrun", "simctl", "get_app_container", device["id"], app["id"], "app"])
    path = Path(location).expanduser()
    if not path.is_absolute() or not path.is_dir():
        raise ValueError("Select an existing absolute app directory")
    return {**data, "app_path": str(path.resolve()), "app_path_source": "project" if project else "simulator",
            "device_name": device["name"], "app_name": app["name"], "skill_path": str(SHOWTIME / "SKILL.md")}


def create(data: dict) -> dict:
    root = _root()
    if (root / "run.json").is_file():
        raise ValueError("Выбрана папка одного проекта. Выберите родительскую папку проектов.")
    brief = _brief(data)
    root.mkdir(parents=True, exist_ok=True)
    project_id = time.strftime("studio-%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:12]
    destination = root / project_id
    # All paths recorded by note are relative. Publish only after both upstream steps succeed.
    with tempfile.TemporaryDirectory(prefix=".planning-", dir=root) as temporary:
        directory = Path(temporary) / project_id
        _run(directory, "init", "--app-path", brief["app_path"], "--simulator", brief["device"])
        (directory / BRIEF).write_text(json.dumps(brief, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        _run(directory, "note", "--status", "planning",
             "--next-step", "Review the Studio brief and present the scenario, composition and timing for approval.",
             "--artifact", f"studio_brief={BRIEF}")
        if destination.exists():
            raise FileExistsError("Studio project already exists")
        directory.rename(destination)
    return _read(destination)
