"""Shared, per-checkout folder selection for the gallery, CLI and MCP."""
import json
import os
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / ".folders.json"


def get_folders():
    paths = {
        "runs": os.environ.get("SHOWTIME_RUNS", Path.home() / "showtime-runs"),
        "exports": os.environ.get("SHOWTIME_STUDIO_EXPORTS", ROOT / "exports"),
    }
    try:
        paths.update(json.loads(CONFIG.read_text(encoding="utf-8")))
    except FileNotFoundError:
        pass
    return {key: str(Path(value).expanduser().resolve()) for key, value in paths.items()}


def set_folders(runs=None, exports=None):
    if runs is None and exports is None:
        raise ValueError("Выберите хотя бы одну папку")
    paths = get_folders()
    for key, value in (("runs", runs), ("exports", exports)):
        if value is None:
            continue
        if not isinstance(value, str) or not value.strip():
            raise ValueError("Укажите путь к папке")
        path = Path(value).expanduser()
        if not path.is_absolute() or not path.is_dir():
            raise ValueError(f"Укажите полный путь к существующей папке: {value}")
        path = path.resolve()
        if path in (Path(path.anchor), Path.home()) or not os.access(path, os.R_OK | os.X_OK):
            raise ValueError("Выберите доступную папку проекта или медиатеки")
        if key == "exports":
            with tempfile.TemporaryDirectory(dir=path):
                pass
        paths[key] = str(path)
    if paths["runs"] == paths["exports"]:
        raise ValueError("Для экспорта выберите отдельную папку")
    with tempfile.NamedTemporaryFile(dir=CONFIG.parent, mode="w", delete=False) as output:
        json.dump(paths, output, ensure_ascii=False, indent=2)
    os.replace(output.name, CONFIG)
    return paths
