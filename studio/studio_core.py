#!/usr/bin/env python3
"""showtime-studio core: variants (tap-zoom camera, UI sound design) for showtime runs.

Works on any showtime run directory that has a master video and an edited
events file (edit/events.json or edit2/events.json, or run.json artifacts).
All post-production happens on the finished constant-60-fps master; the
original take and showtime manifests stay untouched.
"""
from __future__ import annotations

from fractions import Fraction
from functools import lru_cache
import hashlib
import io
import shlex
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
import wave
from pathlib import Path

import folders
import numpy as np
from PIL import Image, ImageColor, ImageOps

STUDIO = Path(__file__).resolve().parent
SHIM_DIR = Path(os.environ.get("SHOWTIME_STUDIO_BIN", STUDIO / "bin"))
SHOWTIME = STUDIO.parent if (STUDIO.parent / "scripts/render_quality.py").is_file() else Path.home() / "showtime"
FPS = 60
W = H = 1920
SR = 48000


# --------------------------------------------------------------------------- utils
def ensure_ffmpeg_shim() -> None:
    """ffmpeg 9 removed -vsync which showtime's render_quality still passes."""
    SHIM_DIR.mkdir(parents=True, exist_ok=True)
    shim = SHIM_DIR / "ffmpeg"
    executable = shutil.which("ffmpeg")
    if not executable:
        raise FileNotFoundError("ffmpeg not found on PATH")
    script = (
            '#!/bin/bash\n'
            'args=(); while [ $# -gt 0 ]; do\n'
            '  if [ "$1" = "-vsync" ]; then\n'
            '    case "$2" in 0|passthrough) args+=("-fps_mode" "passthrough");; '
            '1|cfr) args+=("-fps_mode" "cfr");; 2|vfr) args+=("-fps_mode" "vfr");; '
            '*) args+=("-fps_mode" "auto");; esac; shift 2\n'
            '  else args+=("$1"); shift; fi\n'
            'done\n'
            'exec ' + shlex.quote(executable) + ' "${args[@]}"\n')
    if not shim.exists() or shim.read_text() != script:
        with tempfile.NamedTemporaryFile(mode="w", dir=SHIM_DIR, delete=False) as tmp:
            tmp.write(script)
        Path(tmp.name).chmod(0o755)
        os.replace(tmp.name, shim)


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def probe_video(path: Path) -> dict:
    out = subprocess.check_output(["ffprobe", "-v", "error", "-show_entries",
                                   "stream=codec_type,codec_name,width,height,r_frame_rate,avg_frame_rate,nb_frames,duration,channels:format=duration",
                                   "-of", "json", str(path)], text=True)
    j = json.loads(out)
    v = next(s for s in j["streams"] if s["codec_type"] == "video")
    a = next((s for s in j["streams"] if s["codec_type"] == "audio"), None)
    return {"width": v["width"], "height": v["height"], "fps": v.get("avg_frame_rate"),
            "frames": int(v.get("nb_frames") or 0), "duration": float(j["format"]["duration"]),
            "video_codec": v.get("codec_name"), "audio": (a or {}).get("codec_name"),
            "audio_channels": (a or {}).get("channels")}


@lru_cache(maxsize=512)
def _video_metadata(path: Path, size: int, mtime_ns: int, inode: int):
    """The stat fields invalidate cached probes and hashes after a replacement."""
    return probe_video(path), sha256_file(path)


# --------------------------------------------------------------------------- runs
def runs_root() -> Path:
    return Path(folders.get_folders()["runs"])


def exports_root() -> Path:
    return Path(folders.get_folders()["exports"])


def find_run(run: str | Path) -> Path:
    p = Path(run).expanduser()
    if p.is_dir() and (p / "run.json").exists():
        return p.resolve()
    root = runs_root()
    if (root / "run.json").is_file() and root.name == str(run):
        return root
    cand = root / str(run)
    if cand.is_dir() and (cand / "run.json").exists():
        return cand.resolve()
    matches = [d for d in root.glob("*") if d.is_dir() and str(run).lower() in d.name.lower()]
    if len(matches) == 1:
        return matches[0].resolve()
    raise FileNotFoundError(f"showtime run not found: {run}")


def _load_json(path: Path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def run_events(run_dir: Path) -> list[dict]:
    """Tap events of the take in output timeline seconds and viewport points."""
    for rel in ("edit2/events.json", "edit/events.json", "events.json"):
        p = run_dir / rel
        if p.is_file():
            j = _load_json(p, {}) or {}
            cs = j.get("coordinate_space") or {"width": 402, "height": 874}
            return [dict(e, cs=cs, time=float(e["time"]), x=float(e["x"]), y=float(e["y"]))
                    for e in j.get("events", []) if all(k in e for k in ("time", "x", "y"))]
    r = _load_json(run_dir / "run.json", {}) or {}
    actions = r.get("artifacts", {}).get("actions")
    if actions and (run_dir / actions).is_file():
        j = _load_json(run_dir / actions, {}) or {}
        cs = j.get("coordinate_space") or {"width": 402, "height": 874}
        return [{"id": e["id"], "time": float(e["source_start"]), "x": float(e["point"][0]),
                 "y": float(e["point"][1]), "type": e.get("type", "tap"), "cs": cs}
                for e in j.get("events", []) if e.get("point")]
    return []


def events_for_master(run_dir: Path, master: Path) -> dict:
    """Return coordinate_space, events, and stage geometry mapped to master timeline."""
    r = _load_json(run_dir / "run.json", {}) or {}
    art = r.get("artifacts", {})
    # events file matching this master
    candidates = []
    for key in ("events",):
        if art.get(key):
            candidates.append(run_dir / art[key])
    candidates += [run_dir / "edit2/events.json", run_dir / "edit/events.json"]
    ev = None
    for c in candidates:
        if c.is_file():
            ev = _load_json(c)
            break
    if not ev:
        raise FileNotFoundError(f"no edited events file in {run_dir}")
    cs = ev.get("coordinate_space") or {"width": 402, "height": 874}
    events = [{"id": e.get("id"), "time": float(e["time"]), "x": float(e["x"]), "y": float(e["y"]),
               "type": e.get("type", "tap")} for e in ev.get("events", [])
              if e.get("type", "tap") == "tap" and "time" in e]
    geo = _load_json(run_dir / "stage/geometry.json") or {}
    screen = geo.get("screen")
    if not screen:
        raise FileNotFoundError(f"stage/geometry.json missing in {run_dir}")
    sx, sy, sw, sh = screen
    for e in events:
        e["stage_x"] = sx + e["x"] / cs["width"] * sw
        e["stage_y"] = sy + e["y"] / cs["height"] * sh
    return {"coordinate_space": cs, "events": events, "screen": screen, "geometry": geo,
            "master_duration": None}


def list_runs() -> list[dict]:
    out = []
    root = runs_root()
    if not root.is_dir():
        return out
    for d in ([root] if (root / "run.json").is_file() else sorted(root.iterdir())):
        if not (d / "run.json").is_file():
            continue
        r = _load_json(d / "run.json", {}) or {}
        sc = _load_json(d / "scenario.json", {}) or {}
        story = (sc.get("content") or {}).get("story") or {}
        vids = []
        for p in sorted(d.rglob("*.mp4")):
            if p.name.startswith(".") or "render-work" in p.parts or "event-edit" in p.parts or "stage" in p.parts or "rehearsal" in p.parts:
                continue
            try:
                stat = p.stat()
                info, digest = _video_metadata(p, stat.st_size, stat.st_mtime_ns, stat.st_ino)
            except Exception:
                continue
            rel = str(p.relative_to(d))
            vids.append({"id": rel, "path": str(p), "sha256": digest,
                         "size_mb": round(stat.st_size / 1048576, 2),
                         "duration": round(info["duration"], 3), "frames": info["frames"],
                         "fps": info.get("fps"), "audio": info["audio"], "resolution": f'{info["width"]}x{info["height"]}'})
        out.append({"run_id": d.name, "dir": str(d), "status": r.get("status"), "next_step": r.get("next_step"),
                    "app_path": r.get("app_path"), "simulator": r.get("simulator"),
                    "story": story.get("context", ""), "scenario_id": sc.get("scenario_id"),
                    "videos": vids})
    return out


# --------------------------------------------------------------------------- zoom camera
def ease_out_cubic(u: float) -> float:
    return 1 - (1 - u) ** 3


def ease_in_out_cubic(u: float) -> float:
    return 4 * u * u * u if u < 0.5 else 1 - (-2 * u + 2) ** 3 / 2


def build_zoom_segments(events: list[dict], duration: float, params: dict) -> list[tuple]:
    def number(key, default, low, high):
        value = params.get(key, default)
        if type(value) not in (float, int) or not low <= value <= high:
            raise ValueError(f"{key} must be between {low} and {high}")
        return float(value)

    zoom = number("zoom", 1.42, 1, 4)
    lead = number("in_lead", 0.54, 0, 60)
    hold = number("hold", 1.1, 0, 60)
    release = number("out", 0.6, 0, 60)
    focus = params.get("focus", "first-centered")
    if focus not in ("centered", "first-centered", "target"):
        raise ValueError("invalid zoom focus")
    center = (W / 2, H / 2)
    half = W / (2 * zoom)
    taps = sorted((e for e in events if 0 <= e["time"] < duration), key=lambda e: e["time"])
    segments = []
    cursor, scale, point = 0.0, 1.0, center

    def move(end, target_scale, target):
        nonlocal cursor, scale, point
        if end > cursor:
            segments.append((cursor, end, scale, target_scale, point, target))
        cursor, scale, point = end, target_scale, target

    for i, tap in enumerate(taps):
        time_s = tap["time"]
        target = center
        if focus == "target" or (focus == "first-centered" and i):
            target = tuple(min(max(tap.get(key, size / 2), half), size - half)
                           for key, size in (("stage_x", W), ("stage_y", H)))
        move(max(cursor, time_s - lead), scale, point)
        move(time_s, zoom, target)
        # Nearby taps share a close-up. Pan directly instead of interrupting a release.
        if i + 1 < len(taps) and taps[i + 1]["time"] - lead < time_s + hold + release:
            continue
        move(min(duration, time_s + hold), zoom, target)
        move(min(duration, cursor + release), 1.0, center)
    move(duration + 1, 1.0, center)
    return segments


def zoom_state(segs, t):
    for (t0, t1, z0, z1, c0, c1) in segs:
        if t0 <= t < t1:
            u = (t - t0) / (t1 - t0) if t1 > t0 else 1.0
            if z1 > z0:
                e = ease_out_cubic(u)
            else:
                e = ease_in_out_cubic(u)
            z = z0 + (z1 - z0) * e
            cx = c0[0] + (c1[0] - c0[0]) * e
            cy = c0[1] + (c1[1] - c0[1]) * e
            half = W / (2 * z)
            cx = min(max(cx, half), W - half)
            cy = min(max(cy, half), H - half)
            return z, cx, cy
    return 1.0, 960.0, 960.0


def background_image(spec: str, *, preserve_alpha: bool = False) -> Image.Image:
    """Prepare a delivery-size canvas, with centered cover for image files."""
    if preserve_alpha and spec == "transparent":
        return Image.new("RGBA", (W, H))
    if not isinstance(spec, str) or not spec:
        raise ValueError("Expected a color, gradient or absolute image path")
    color = r"#[0-9a-fA-F]{6}"
    if re.fullmatch(color, spec):
        return Image.new("RGB", (W, H), ImageColor.getrgb(spec))
    gradient = re.fullmatch(rf"({color}):({color})(?:@([+-]?[0-9]+(?:[.][0-9]+)?))?", spec)
    if gradient:
        first, last, degrees = gradient.groups()
        angle = math.radians(float(degrees or 180) % 360)
        if not math.isfinite(angle):
            raise ValueError("Invalid gradient angle")
        # CSS projects the corners onto an axis clockwise from up.
        dx, dy = round(math.sin(angle), 12), round(-math.cos(angle), 12)
        x = np.arange(W, dtype=np.float32) * dx
        y = np.arange(H, dtype=np.float32) * dy
        position = y[:, None] + x
        position -= position.min()
        position /= position.max()
        start = ImageColor.getrgb(first)
        stop = ImageColor.getrgb(last)
        pixels = np.empty((H, W, 3), dtype=np.uint8)
        for i, (a, b) in enumerate(zip(start, stop)):
            pixels[:, :, i] = np.rint(a + (b - a) * position)
        return Image.fromarray(pixels)
    path = Path(spec)
    if not path.is_absolute() or not path.is_file():
        raise ValueError("Expected #RRGGBB, #RRGGBB:#RRGGBB[@angle] or an absolute PNG/JPEG path")
    with Image.open(path, formats=("PNG", "JPEG")) as source:
        oriented = ImageOps.exif_transpose(source)
        fitted = ImageOps.fit(oriented.convert("RGBA"), (W, H), method=Image.Resampling.LANCZOS)
        if preserve_alpha and source.format == "PNG":
            return fitted
        base = Image.new("RGB", (W, H), "black")
        base.paste(fitted, mask=fitted.getchannel("A"))
        return base


def prepare_stage(master: Path, background: str, *, preserve_alpha: bool = False):
    """Precompose static hardware once. Only the masked screen changes per frame."""
    if master.name != "showtime.mp4":
        raise ValueError("Background replacement requires a stationary showtime.mp4 master")
    stage = master.parent / "stage"
    geometry = _load_json(stage / "geometry.json")
    report = _load_json(master.with_suffix(".render.json"), {}) or {}
    if not isinstance(geometry, dict) or not isinstance(report, dict):
        raise ValueError("Missing or invalid stage geometry")
    if "geometry" in report and report["geometry"] != geometry:
        raise ValueError("Stage geometry differs from the master render report")

    def bounds(key):
        rect = geometry.get(key)
        if not isinstance(rect, list) or len(rect) != 4 or any(type(v) is not int for v in rect):
            raise ValueError(f"Invalid {key} rectangle in stage geometry")
        x, y, width, height = rect
        if not (0 <= x < x + width <= W and 0 <= y < y + height <= H):
            raise ValueError(f"Invalid {key} bounds in stage geometry")
        return x, y, x + width, y + height

    left, top, right, bottom = bounds("device")
    screen = bounds("screen")
    x, y, x2, y2 = screen
    if not (left <= x < x2 <= right and top <= y < y2 <= bottom):
        raise ValueError("Screen must fit inside the device")
    canvas = background_image(background, preserve_alpha=preserve_alpha)
    with Image.open(stage / "device-layer.png", formats=("PNG",)) as layer:
        if layer.size != (W, H) or layer.mode != "RGBA":
            raise ValueError("Device layer must match the canvas and contain alpha")
        alpha = layer.getchannel("A")
        box = alpha.getbbox()
        if not box or not (left <= box[0] and top <= box[1] and box[2] <= right and box[3] <= bottom):
            raise ValueError("Device layer does not match stage geometry")
        if canvas.mode == "RGBA":
            # Straight-alpha paste would multiply partially transparent edges twice.
            canvas.alpha_composite(layer)
        else:
            canvas.paste(layer, mask=alpha)
    with Image.open(stage / "screen-mask.png", formats=("PNG",)) as source:
        if source.size != (x2 - x, y2 - y) or source.mode != "L" or not source.getbbox():
            raise ValueError("Screen mask does not match stage geometry")
        mask = source.copy()
    return canvas, screen, mask


def _validate_master(info: dict) -> None:
    if (info["width"], info["height"]) != (W, H) or Fraction(info["fps"]) != FPS:
        raise ValueError(f"Camera and background effects require a {W}x{H} master at {FPS} fps")


def _compose_frame(rgb: bytes, stage, camera) -> Image.Image:
    """Use the same full-resolution composition for previews and video."""
    image = Image.frombytes("RGB", (W, H), rgb)
    if stage:
        canvas, screen, mask = stage
        live_screen = image.crop(screen)
        image = canvas.copy()
        if image.mode == "RGBA":
            live_screen.putalpha(mask)
            image.alpha_composite(live_screen, dest=screen[:2])
        else:
            image.paste(live_screen, screen, mask)
    z, cx, cy = camera
    if z > 1.000001:
        half = W / (2 * z)
        box = (cx - half, cy - half, cx + half, cy + half)
        image = image.resize((W, H), Image.Resampling.LANCZOS, box=box)
    return image


@lru_cache(maxsize=4)
def _decode_frame(master: Path, frame: int, fps: Fraction, standard: bool,
                  size: int, mtime_ns: int, inode: int) -> bytes:
    # Preserve original pixels for the compositor. Bound other sources before piping.
    output = (["-f", "rawvideo", "-pix_fmt", "rgb24"] if standard else
              ["-vf", "scale=min(880\\,iw):min(880\\,ih):force_original_aspect_ratio=decrease",
               "-f", "image2pipe", "-c:v", "ppm"])
    raw = subprocess.check_output([
        "ffmpeg", "-v", "error", "-ss", f"{float(frame / fps):.9f}", "-i", str(master),
        "-map", "0:v:0", "-frames:v", "1", *output, "-"
    ], timeout=15)
    if not raw or (standard and len(raw) != W * H * 3):
        raise ValueError("Could not decode preview frame")
    return raw


def _still_frame(master: Path, time_s: float, zoom: dict | None, background: str | None,
                 *, full_size: bool) -> Image.Image:
    """Decode once and apply the same stage and camera as the video renderer."""
    if type(time_s) not in (int, float) or not math.isfinite(time_s) or time_s < 0:
        raise ValueError("Preview time must be a non-negative number")
    if zoom is not None and not isinstance(zoom, dict):
        raise ValueError("Expected a zoom object or null")
    stat = master.stat()
    identity = (stat.st_size, stat.st_mtime_ns, stat.st_ino)
    info, _ = _video_metadata(master, *identity)
    fps = Fraction(info["fps"])
    if fps <= 0:
        raise ValueError("Invalid video frame rate")
    standard = (info["width"], info["height"], fps) == (W, H, FPS)
    duration = info["duration"]
    count = info["frames"] or round(duration * fps)
    frame = min(count - 1, int(min(time_s, duration) * fps + 1e-9))
    if full_size or zoom is not None or background is not None:
        _validate_master(info)
    segments = []
    if zoom is not None:
        run = next((p for p in master.parents if (p / "run.json").is_file()), master.parent)
        events = events_for_master(run, master)["events"]
        segments = build_zoom_segments(events, duration, zoom)
    stage = None
    if background is not None:
        stage = prepare_stage(master, background, preserve_alpha=full_size or background == "transparent")
    data = _decode_frame(master, frame, fps, standard, *identity)
    if not standard:
        return Image.open(io.BytesIO(data), formats=("PPM",))
    return _compose_frame(data, stage, zoom_state(segments, frame / FPS))


def preview_frame(master: Path, time_s: float, zoom: dict | None, background: str | None) -> bytes:
    """Return an 880 px preview as JPEG, or RGBA PNG for transparent cutouts."""
    image = _still_frame(master, time_s, zoom, background, full_size=False)
    image.thumbnail((880, 880), Image.Resampling.LANCZOS)
    output = io.BytesIO()
    if image.mode == "RGBA":
        image.save(output, format="PNG", compress_level=2)
    else:
        image.save(output, format="JPEG", quality=91, subsampling=0)
    return output.getvalue()


def export_png(master: Path, time_s: float, zoom: dict | None, background: str | None) -> bytes:
    """Return a full-resolution still, preserving alpha on transparent and PNG backgrounds."""
    image = _still_frame(master, time_s, zoom, background, full_size=True)
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def render_zoom_frames(master: Path, out: Path, events: list[dict], params: dict | None,
                       background: str | None = None) -> None:
    info = probe_video(master)
    _validate_master(info)
    segs = build_zoom_segments(events, info["duration"], params) if params else []
    stage = prepare_stage(master, background) if background is not None else None
    ffmpeg = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-xerror"]
    decode = ffmpeg + ["-i", str(master), "-map", "0:v:0", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
    encode = ffmpeg + ["-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                       "-r", str(FPS), "-i", "-", "-an", "-c:v", "libx264", "-preset", "medium",
                       "-crf", "16", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out)]
    nbytes = W * H * 3
    frames = 0
    with subprocess.Popen(decode, stdout=subprocess.PIPE) as dec, \
            subprocess.Popen(encode, stdin=subprocess.PIPE) as enc:
        while buf := dec.stdout.read(nbytes):
            if len(buf) != nbytes:
                raise RuntimeError("incomplete decoded frame")
            camera = zoom_state(segs, frames / FPS)
            if stage or camera[0] > 1.000001:
                buf = _compose_frame(buf, stage, camera).tobytes()
            try:
                enc.stdin.write(buf)
            except BrokenPipeError:
                raise RuntimeError(f"video encoder stopped after {frames} frames") from None
            frames += 1
    if dec.returncode or enc.returncode or not frames or info["frames"] not in (0, frames):
        raise RuntimeError(f"zoom render failed after {frames} frames")


# --------------------------------------------------------------------------- sound design
SOUND_PRESETS = ("soft", "minimal", "ui-click")


def validate_sound(preset: str, volume: float) -> None:
    if preset not in SOUND_PRESETS:
        raise ValueError(f"preset must be one of {', '.join(SOUND_PRESETS)}")
    if type(volume) not in (int, float) or not 0 <= volume <= 1:
        raise ValueError("volume must be between 0 and 1")


def _soft_click() -> np.ndarray:
    """A short falling resonance with two damped overtones and no noise burst."""
    t = np.arange(round(0.042 * SR)) / SR
    # The body settles from 460 to 235 Hz. Integrate pitch for continuous phase.
    phase = 2 * np.pi * (235 * t + 225 * 0.006 * (1 - np.exp(-t / 0.006)))
    body = np.sin(phase) * np.exp(-t / 0.009)
    texture = (0.38 * np.sin(2 * np.pi * 930 * t) + 0.15 * np.sin(2 * np.pi * 1430 * t))
    signal = body + texture * np.exp(-t / 0.004)
    signal *= np.sin(0.5 * np.pi * np.minimum(1, t / 0.0012)) ** 2
    signal *= np.minimum(1, (t[-1] - t) / 0.006)
    return signal / np.max(np.abs(signal))


def synth_soundtrack(duration: float, events: list[dict], zoom_params: dict | None,
                     preset: str = "soft", volume: float = 1.0) -> bytes:
    """Synthesize stereo PCM. Volume is linear gain applied after peak control."""
    validate_sound(preset, volume)
    rng = np.random.default_rng(7)
    n = int(round(duration * SR))
    mix = np.zeros((n, 2), dtype=np.float64)

    def add(sig, t, pan=0.0, gain=1.0):
        start = int(round(t * SR))
        if start < 0:
            sig = sig[-start:]
            start = 0
        end = min(n, start + len(sig))
        if end <= start:
            return
        left = math.sqrt((1 - pan) / 2)
        right = math.sqrt((1 + pan) / 2)
        mix[start:end, 0] += sig[:end - start] * gain * left * math.sqrt(2)
        mix[start:end, 1] += sig[:end - start] * gain * right * math.sqrt(2)

    def legacy_click(duration=0.055):
        t = np.arange(int(duration * SR)) / SR
        env = np.exp(-t / 0.008)
        noise = rng.standard_normal(len(t)) * np.exp(-t / 0.0025)
        tick = np.sin(2 * np.pi * 2100 * t) * env * 0.55
        thump = np.sin(2 * np.pi * 190 * t) * np.exp(-t / 0.02) * 0.5
        noise = np.diff(noise, prepend=0.0)
        sig = 0.55 * tick + 0.45 * thump + 0.5 * noise
        sig = np.concatenate([np.zeros(int(0.002 * SR)), sig])
        sig *= np.minimum(1.0, np.arange(len(sig)) / (0.0008 * SR))
        return sig

    def whoosh(duration, f_start, f_end, peak):
        m = int(duration * SR)
        t = np.arange(m) / SR
        u = t / duration
        noise = rng.standard_normal(m)
        out = np.zeros(m)
        low = band = 0.0
        q = 0.9
        for i in range(m):
            f = f_start + (f_end - f_start) * (u[i] ** 1.3)
            fc = 2 * math.sin(math.pi * f / SR)
            high = noise[i] - low - q * band
            band += fc * high
            low += fc * band
            out[i] = band
        env = np.where(u < peak,
                       np.sin(0.5 * math.pi * (u / peak)) ** 2,
                       np.cos(0.5 * math.pi * ((u - peak) / (1 - peak))) ** 2)
        if preset == "soft":
            # Roll off the noise above the moving band to soften its top end.
            window = np.hanning(21)
            out = np.convolve(out, window / window.sum(), mode="same")
        out *= env
        out /= (np.max(np.abs(out)) + 1e-9)
        return out

    legacy = preset == "ui-click"
    if legacy:
        for e in events:
            add(legacy_click(), e["time"] - 0.006, gain=0.62)
    else:
        click = _soft_click()
        for e in events:
            add(click, e["time"], gain=0.34)

    if zoom_params is not None and preset != "minimal":
        for start, end, z0, z1, _, _ in build_zoom_segments(events, duration, zoom_params):
            if end - start < 1 / FPS or z0 == z1:
                continue
            if z1 > z0:
                low, high, gain = (380, 2600, 0.42) if legacy else (330, 1360, 0.052)
                add(whoosh(end - start, low, high, peak=0.72), start, pan=-0.15, gain=gain)
            else:
                high, low, gain = (2400, 320, 0.30) if legacy else (1150, 290, 0.038)
                add(whoosh(end - start, high, low, peak=0.35), start, pan=0.12, gain=gain)

    peak = np.max(np.abs(mix), initial=0.0)
    if legacy and peak > 0:
        mix = mix / peak * 0.70
        mix = np.tanh(mix * 1.15) / np.tanh(1.15) * 0.70
    elif peak > 0.63:
        # Keep headroom for AAC on coincident taps without boosting quiet sounds.
        mix *= 0.63 / peak
    pcm = (np.clip(mix * volume, -1, 1) * 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    return buf.getvalue()


def mux_audio(video: Path, wav_bytes: bytes, out: Path) -> None:
    with tempfile.TemporaryDirectory() as td:
        wav = Path(td) / "sound.wav"
        wav.write_bytes(wav_bytes)
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(video), "-i", str(wav),
                        "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy", "-c:a", "aac", "-b:a", "192k",
                        "-ar", "48000", "-shortest", "-movflags", "+faststart", str(out)], check=True)


# --------------------------------------------------------------------------- audit
def audit_video(path: Path) -> dict:
    """showtime render_quality audit. Upstream requires a video-only stream, so a variant with an
    audio track is audited on a lossless video-only remux and the audio stream is reported separately."""
    ensure_ffmpeg_shim()
    env = dict(os.environ)
    env["PATH"] = f"{SHIM_DIR}:{env.get('PATH', '')}"
    info = probe_video(path)
    report_path = path.with_suffix(".audit.json")
    target = path
    tmpdir = None
    video_audited_separately = False
    if info.get("audio"):
        tmpdir = tempfile.mkdtemp()
        target = Path(tmpdir) / "video-only.mp4"
        try:
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(path), "-map", "0:v:0",
                            "-c:v", "copy", "-an", "-movflags", "+faststart", str(target)], check=True)
        except BaseException:
            shutil.rmtree(tmpdir, ignore_errors=True)
            raise
        video_audited_separately = True
    try:
        r = subprocess.run([str(SHOWTIME / ".venv/bin/python"), str(SHOWTIME / "scripts/render_quality.py"),
                            str(target), "--report", str(report_path)], capture_output=True, text=True, env=env)
    finally:
        if tmpdir:
            shutil.rmtree(tmpdir, ignore_errors=True)
    j = _load_json(report_path, {}) or {}
    return {"passed": bool(j.get("passed")) and r.returncode == 0, "returncode": r.returncode,
            "failures": j.get("failures", []),
            "video_audited_separately": video_audited_separately,
            "audio_stream": ({"codec": info.get("audio"), "channels": info.get("audio_channels")} if info.get("audio") else None),
            "stream": {k: j.get("stream", {}).get(k) for k in ("codec_name", "width", "height", "avg_frame_rate", "nb_frames", "duration")},
            "report": str(report_path)}


# --------------------------------------------------------------------------- variants
def render_variant(run: str, master: str | None = None, name: str | None = None,
                   zoom: dict | None = None, sound: bool = False, preset: str = "soft",
                   audit: bool = True, volume: float = 1.0, background: str | None = None) -> dict:
    validate_sound(preset, volume)
    run_dir = find_run(run)
    if name is not None and (not name.strip() or name.startswith(".") or name.endswith(".audit") or Path(name).name != name or "\\" in name):
        raise ValueError("name must be a single, visible file stem")
    if zoom is True or zoom == {}:
        zoom = {"zoom": 1.42}
    if zoom is not None and zoom is not False and not isinstance(zoom, dict):
        raise ValueError("zoom must be a boolean or an object")
    master_rel = master or "showtime.mp4"
    master_path = (run_dir / master_rel).resolve()
    if not master_path.is_relative_to(run_dir) or master_path.suffix.lower() != ".mp4":
        raise ValueError("master must be an MP4 inside the run")
    if not master_path.is_file():
        raise FileNotFoundError(f"master not found: {master_path}")
    if background is not None and master_path != run_dir / "showtime.mp4":
        raise ValueError("Background replacement requires the run's stationary showtime.mp4")
    duration = probe_video(master_path)["duration"]
    events = events_for_master(run_dir, master_path)["events"] if zoom or sound else []
    events = sorted((e for e in events if 0 <= e["time"] < duration), key=lambda e: e["time"])
    stem = name or ("variant-" + time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:10])
    out_dir = exports_root() / run_dir.name
    if out_dir.is_symlink() or out_dir.resolve() == run_dir:
        raise ValueError("invalid export directory")
    out_dir.mkdir(parents=True, exist_ok=True)
    final = out_dir / f"{stem}.mp4"
    recipe = {"run_id": run_dir.name, "background": background, "master": str(master_path), "duration": duration,
              "zoom": zoom if zoom else None, "sound": bool(sound), "sound_preset": preset if sound else None,
              "volume": volume if sound else None, "events": events, "created": time.strftime("%Y-%m-%d %H:%M:%S")}
    with tempfile.TemporaryDirectory(dir=out_dir) as td:
        work = Path(td)
        staged = work / final.name
        video_src = master_path
        if zoom or background is not None:
            zoomed = work / ".zoomed.mp4"
            render_zoom_frames(master_path, zoomed, events, zoom, background)
            video_src = zoomed
        if sound:
            wav_bytes = synth_soundtrack(duration, events, zoom if zoom else None, preset, volume)
            mux_audio(video_src, wav_bytes, staged)
        else:
            shutil.copyfile(video_src, staged)
        info = probe_video(staged)
        audit_res = audit_video(staged) if audit else None
        report = final.with_suffix(".audit.json")
        if audit_res:
            audit_res["report"] = str(report)
        recipe.update({"file": str(final), "sha256": sha256_file(staged), "audit": audit_res, "info": info})
        metadata = staged.with_suffix(".json")
        metadata.write_text(json.dumps(recipe, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        # Publish only fully encoded files. Same-filesystem replacement keeps active readers intact.
        if audit_res:
            staged.with_suffix(".audit.json").replace(report)
        staged.replace(final)
        metadata.replace(final.with_suffix(".json"))
        if not audit_res:
            report.unlink(missing_ok=True)
    return recipe


def list_exports(run_id: str | None = None) -> list[dict]:
    out = []
    root = exports_root()
    if not root.is_dir():
        return out
    for d in sorted(root.iterdir()):
        if not d.is_dir() or (run_id and run_id not in d.name):
            continue
        for meta in sorted(d.glob("*.json")):
            j = _load_json(meta, {}) or {}
            mp4 = meta.with_suffix(".mp4")
            if not mp4.is_file() or not j.get("file"):
                continue
            out.append({"run_id": d.name, "name": meta.stem, "master": j.get("master"), "file": str(mp4), "meta": str(meta),
                        "sha256": j.get("sha256"), "duration": j.get("duration"),
                        "zoom": j.get("zoom"), "background": j.get("background"), "sound": j.get("sound"),
                        "sound_preset": j.get("sound_preset"), "volume": j.get("volume", 1.0 if j.get("sound") else None),
                        "audit_passed": (j.get("audit") or {}).get("passed"),
                        "info": j.get("info") or probe_video(mp4)})
    return out


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "list"
    if cmd == "list":
        print(json.dumps({"runs": list_runs(), "exports": list_exports()}, ensure_ascii=False, indent=2))
    elif cmd == "render":
        # render <run> --name X --zoom '{"zoom":1.42}' --sound
        import argparse
        ap = argparse.ArgumentParser()
        ap.add_argument("run")
        ap.add_argument("--master", default=None)
        ap.add_argument("--name", default=None)
        ap.add_argument("--zoom", default=None, help="JSON object or 'none'")
        ap.add_argument("--background", help="#RRGGBB, #RRGGBB:#RRGGBB[@angle] or absolute path to PNG/JPEG")
        ap.add_argument("--sound", action="store_true")
        ap.add_argument("--preset", choices=SOUND_PRESETS, default="soft")
        ap.add_argument("--volume", type=float, default=1.0, help="Linear gain from 0 to 1")
        ap.add_argument("--no-audit", action="store_true")
        a = ap.parse_args(sys.argv[2:])
        z = None
        if a.zoom and a.zoom != "none":
            try:
                z = json.loads(a.zoom)
            except ValueError:
                ap.error("--zoom expects a JSON object such as '{\"zoom\":1.42}' or 'none'")
        res = render_variant(a.run, a.master, a.name, z, a.sound, preset=a.preset, audit=not a.no_audit,
                             volume=a.volume, background=a.background)
        print(json.dumps(res, ensure_ascii=False, indent=2))
