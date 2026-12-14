"""Studio preflight. Keep this module usable with only the standard library."""
import argparse
import folders
import importlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent


def command(*args):
    result = subprocess.run(args, capture_output=True, text=True, timeout=15)
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[-500:] or "command failed")
    return result.stdout


def writable(directory):
    parent = directory
    while not parent.exists():
        parent = parent.parent
    with tempfile.TemporaryDirectory(dir=parent):
        pass
    return str(directory)


def package(module, minimum):
    version = importlib.import_module(module).__version__
    if tuple(map(int, re.findall(r'\d+', version)[:2])) < minimum:
        raise ValueError(f"{version} installed, need {minimum[0]}.{minimum[1]}+")
    return version


def encoders():
    output = command("ffmpeg", "-hide_banner", "-encoders")
    for name in ("libx264", "aac"):
        if not re.search(r"^\s*\S+\s+" + name + r"\s", output, re.M):
            raise ValueError("missing encoder " + name)
    return "libx264 + AAC"


def ffmpeg_shim():
    """FFmpeg 9 removed -vsync; upstream render_quality needs the studio/bin wrapper."""
    import studio_core
    studio_core.ensure_ffmpeg_shim()
    shim = studio_core.SHIM_DIR / "ffmpeg"
    result = subprocess.run([str(shim), "-vsync", "0", "-version"], capture_output=True, text=True, timeout=15)
    if result.returncode or not result.stdout.strip():
        raise RuntimeError((result.stderr.strip() or "ffmpeg shim failed")[-300:])
    return "ffmpeg 9 -vsync passthrough via " + str(shim.parent)


def check():
    checks = []

    def test(name, action, fix, optional=False):
        try:
            detail = action()
            if not detail:
                raise ValueError("not available")
            checks.append(dict(name=name, status="ok", detail=detail))
        except Exception as exc:
            checks.append(dict(name=name, status="warning" if optional else "error",
                               detail=str(exc), fix=fix))

    test("Python", lambda: sys.version.split()[0] if sys.version_info >= (3, 10) else None,
         "Use Python 3.10+ (recommended 3.12).")
    for module, minimum in (("numpy", (1, 26)), ("PIL", (10, 0))):
        test("Pillow" if module == "PIL" else module, lambda: package(module, minimum),
             "Run ./studio/setup.sh from the repository root.")
    for exe in ("ffmpeg", "ffprobe"):
        test(exe, lambda: command(exe, "-version").splitlines()[0],
             "Install FFmpeg and add its bin directory to PATH (macOS: brew install ffmpeg).")
    if checks[-2]["status"] == "ok":
        test("Encoders", encoders, "Install an FFmpeg build with libx264 and AAC.")
    test("Showtime audit", lambda: command(str(ROOT.parent / ".venv/bin/python"),
         str(ROOT.parent / "scripts/render_quality.py"), "--help").splitlines()[0],
         "Set up the upstream environment following docs/install.md.")
    test("AXe", lambda: command("axe", "--version").splitlines()[0].strip(),
         "Install AXe for simulator input: brew install cameroncooke/axe/axe")
    test("FFmpeg shim", ffmpeg_shim,
         "Set SHOWTIME_STUDIO_BIN to a writable directory so Studio can create its ffmpeg shim.")
    paths = folders.get_folders()
    test("SHOWTIME_STUDIO_EXPORTS", lambda: writable(Path(paths["exports"])),
         "Choose a writable export directory in Studio.")
    test("SHOWTIME_STUDIO_BIN", lambda: writable(Path(os.environ.get("SHOWTIME_STUDIO_BIN", ROOT / "bin"))),
         "Set SHOWTIME_STUDIO_BIN to a writable directory.")
    runs = Path(paths["runs"])
    test("Runs", lambda: str(runs) if (runs / "run.json").is_file() or any(runs.glob("*/run.json")) else None,
         "Choose a showtime run or its parent in Studio.", optional=True)
    return {"ok": all(c["status"] != "error" for c in checks), "checks": checks}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    options = parser.parse_args()
    result = check()
    if options.json:
        print(json.dumps(result, indent=2))
    else:
        for item in result["checks"]:
            print(f"[{item['status']}] {item['name']}: {item['detail']}")
            if "fix" in item:
                print("  →", item["fix"])
    sys.exit(0 if result["ok"] else 1)
