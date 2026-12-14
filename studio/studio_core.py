#!/usr/bin/env python3
"""showtime-studio core: variants (tap-zoom camera, UI sound design) for showtime runs.

Works on any showtime run directory that has a master video and an edited
events file (edit/events.json or edit2/events.json, or run.json artifacts).
All post-production happens on the finished constant-60-fps master; the
original take and showtime manifests stay untouched.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import time
import wave
from pathlib import Path

import numpy as np
from PIL import Image

STUDIO = Path(__file__).resolve().parent
RUNS_ROOT = Path(os.environ.get("SHOWTIME_RUNS", Path.home() / "showtime-runs"))
EXPORTS = Path(os.environ.get("SHOWTIME_STUDIO_EXPORTS", STUDIO / "exports"))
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
    if not shim.exists():
        shim.write_text(
            '#!/bin/bash\n'
            'args=(); while [ $# -gt 0 ]; do\n'
            '  if [ "$1" = "-vsync" ]; then\n'
            '    case "$2" in 0|passthrough) args+=("-fps_mode" "passthrough");; '
            '1|cfr) args+=("-fps_mode" "cfr");; 2|vfr) args+=("-fps_mode" "vfr");; '
            '*) args+=("-fps_mode" "auto");; esac; shift 2\n'
            '  else args+=("$1"); shift; fi\n'
            'done\n'
            'exec /opt/homebrew/bin/ffmpeg "${args[@]}"\n')
        shim.chmod(0o755)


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


def count_frames(path: Path) -> int:
    out = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
                                   "-show_entries", "frame=pts_time", "-of", "csv=p=0", str(path)], text=True)
    return len([x for x in out.split() if x.strip(",")])


# --------------------------------------------------------------------------- runs
def find_run(run: str | Path) -> Path:
    p = Path(run).expanduser()
    if p.is_dir() and (p / "run.json").exists():
        return p.resolve()
    cand = RUNS_ROOT / str(run)
    if cand.is_dir() and (cand / "run.json").exists():
        return cand.resolve()
    matches = [d for d in RUNS_ROOT.glob("*") if d.is_dir() and str(run).lower() in d.name.lower()]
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
            return [{"id": e.get("id"), "time": float(e["time"]), "x": float(e["x"]), "y": float(e["y"]),
                     "type": e.get("type", "tap")} for e in j.get("events", [])
                    if "time" in e and "x" in e and "y" in e] and [dict(cs=cs, **e) for e in j.get("events", []) if "time" in e]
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
    events = [{"id": e["id"], "time": float(e["time"]), "x": float(e["x"]), "y": float(e["y"]),
               "type": e.get("type", "tap")} for e in ev.get("events", []) if "time" in e]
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
    if not RUNS_ROOT.is_dir():
        return out
    for d in sorted(RUNS_ROOT.iterdir()):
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
                info = probe_video(p)
            except Exception:
                continue
            rel = str(p.relative_to(d))
            vids.append({"id": rel, "path": str(p), "sha256": sha256_file(p),
                         "size_mb": round(p.stat().st_size / 1048576, 2),
                         "duration": round(info["duration"], 3), "frames": info["frames"],
                         "audio": info["audio"], "resolution": f'{info["width"]}x{info["height"]}'})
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
    zoom = float(params.get("zoom", 1.42))
    focus = params.get("focus", "first-centered")  # centered | first-centered | target
    in_lead = float(params.get("in_lead", 0.54))
    hold = float(params.get("hold", 1.1))
    out_d = float(params.get("out", 0.6))
    cx0 = cy0 = 960.0
    segs: list[tuple] = []
    t = 0.0
    for i, e in enumerate(events):
        ti = e["time"]
        t_in0 = max(t, ti - in_lead)
        t_in1 = ti
        if focus == "centered" or (focus == "first-centered" and i == 0):
            fx, fy = cx0, cy0
        else:
            fx, fy = e.get("stage_x", cx0), e.get("stage_y", cy0)
        half = W / (2 * zoom)
        fx = min(max(fx, half), W - half)
        fy = min(max(fy, half), H - half)
        f = (fx, fy)
        t_out0 = min(duration, ti + hold)
        t_out1 = min(duration, t_out0 + out_d)
        segs.append((t, t_in0, 1.0, 1.0, (cx0, cy0), (cx0, cy0)))
        segs.append((t_in0, t_in1, 1.0, zoom, (cx0, cy0), f))
        segs.append((t_in1, t_out0, zoom, zoom, f, f))
        segs.append((t_out0, t_out1, zoom, 1.0, f, (cx0, cy0)))
        t = t_out1
    segs.append((t, duration + 1.0, 1.0, 1.0, (cx0, cy0), (cx0, cy0)))
    return segs


def zoom_state(segs, t):
    for (t0, t1, z0, z1, c0, c1) in segs:
        if t0 <= t < t1:
            u = (t - t0) / (t1 - t0) if t1 > t0 else 1.0
            if z1 > z0:
                e = ease_out_cubic(u)
            elif z1 < z0:
                e = ease_in_out_cubic(u)
            else:
                e = 0.0
            z = z0 + (z1 - z0) * e
            cx = c0[0] + (c1[0] - c0[0]) * e
            cy = c0[1] + (c1[1] - c0[1]) * e
            half = W / (2 * z)
            cx = min(max(cx, half), W - half)
            cy = min(max(cy, half), H - half)
            return z, cx, cy
    return 1.0, 960.0, 960.0


def render_zoom_frames(master: Path, out: Path, events: list[dict], params: dict) -> None:
    duration = probe_video(master)["duration"]
    segs = build_zoom_segments(events, duration, params)
    n = count_frames(master)
    dec = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(master),
                            "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE)
    enc = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo",
                            "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-an",
                            "-c:v", "libx264", "-preset", "medium", "-crf", "16", "-pix_fmt", "yuv420p",
                            "-r", str(FPS), "-movflags", "+faststart", str(out)], stdin=subprocess.PIPE)
    nbytes = W * H * 3
    for i in range(n):
        buf = dec.stdout.read(nbytes)
        if len(buf) < nbytes:
            break
        t = i / FPS
        z, cx, cy = zoom_state(segs, t)
        if abs(z - 1.0) < 1e-6:
            enc.stdin.write(buf)
        else:
            half = W / (2 * z)
            box = (cx - half, cy - half, cx + half, cy + half)
            im = Image.frombytes("RGB", (W, H), buf).resize((W, H), Image.Resampling.LANCZOS, box=box)
            enc.stdin.write(im.tobytes())
    enc.stdin.close()
    dec.stdout.close()
    if dec.wait() != 0 or enc.wait() != 0:
        raise RuntimeError("zoom render failed")


# --------------------------------------------------------------------------- sound design
def synth_soundtrack(duration: float, events: list[dict], zoom_params: dict | None,
                     preset: str = "ui-click") -> bytes:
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

    def click(duration=0.055):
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

    def whoosh(duration, f_start, f_end, peak=0.6, amp=1.0):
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
        out *= env
        out /= (np.max(np.abs(out)) + 1e-9)
        return out * amp

    for e in events:
        add(click(), e["time"] - 0.006, pan=0.0, gain=0.62)
    if zoom_params:
        in_lead = float(zoom_params.get("in_lead", 0.54))
        hold = float(zoom_params.get("hold", 1.1))
        out_d = float(zoom_params.get("out", 0.6))
        for i, e in enumerate(events):
            ti = e["time"]
            t_in0 = max(0.0, ti - in_lead)
            t_out0 = min(duration, ti + hold)
            t_out1 = min(duration, t_out0 + out_d)
            add(whoosh(ti - t_in0, 380, 2600, peak=0.72), t_in0 - 0.01, pan=-0.15 if i == 0 else 0.05, gain=0.42)
            add(whoosh(t_out1 - t_out0, 2400, 320, peak=0.35), t_out0 - 0.01, pan=0.12 if i == 0 else -0.10, gain=0.30)
    peak = np.max(np.abs(mix))
    if peak > 0:
        mix = mix / peak * 0.70
    mix = np.tanh(mix * 1.15) / np.tanh(1.15) * 0.70
    pcm = (np.clip(mix, -1, 1) * 32767).astype(np.int16)
    buf = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
    buf.close()
    with wave.open(buf.name, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())
    data = Path(buf.name).read_bytes()
    os.unlink(buf.name)
    return data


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
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(path), "-map", "0:v:0",
                        "-c:v", "copy", "-an", "-movflags", "+faststart", str(target)], check=True)
        video_audited_separately = True
    r = subprocess.run([str(SHOWTIME / ".venv/bin/python"), str(SHOWTIME / "scripts/render_quality.py"),
                        str(target), "--report", str(report_path)], capture_output=True, text=True, env=env)
    j = _load_json(report_path, {}) or {}
    if tmpdir:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return {"passed": bool(j.get("passed")) and r.returncode == 0, "returncode": r.returncode,
            "failures": j.get("failures", []),
            "video_audited_separately": video_audited_separately,
            "audio_stream": ({"codec": info.get("audio"), "channels": info.get("audio_channels")} if info.get("audio") else None),
            "stream": {k: j.get("stream", {}).get(k) for k in ("codec_name", "width", "height", "avg_frame_rate", "nb_frames", "duration")},
            "report": str(report_path)}


# --------------------------------------------------------------------------- variants
def render_variant(run: str, master: str | None = None, name: str | None = None,
                   zoom: dict | None = None, sound: bool = False, preset: str = "ui-click",
                   audit: bool = True) -> dict:
    run_dir = find_run(run)
    ev_info = events_for_master(run_dir, Path(master) if master else Path(""))
    master_rel = master or "showtime.mp4"
    master_path = (run_dir / master_rel).resolve()
    if not master_path.is_file():
        raise FileNotFoundError(f"master not found: {master_path}")
    duration = probe_video(master_path)["duration"]
    ev_info["master_duration"] = duration
    events = ev_info["events"]
    stem = name or ("variant-" + time.strftime("%H%M%S"))
    out_dir = EXPORTS / run_dir.name
    out_dir.mkdir(parents=True, exist_ok=True)
    final = out_dir / f"{stem}.mp4"
    recipe = {"run_id": run_dir.name, "master": str(master_path), "duration": duration,
              "zoom": zoom if zoom else None, "sound": bool(sound), "sound_preset": preset if sound else None,
              "events": events, "created": time.strftime("%Y-%m-%d %H:%M:%S")}
    with tempfile.TemporaryDirectory() as td:
        work = Path(td)
        video_src = master_path
        if zoom:
            zoomed = work / "zoomed.mp4"
            render_zoom_frames(master_path, zoomed, events, zoom)
            video_src = zoomed
        if sound:
            wav_bytes = synth_soundtrack(duration, events, zoom if zoom else None, preset)
            mux_audio(video_src, wav_bytes, final)
        else:
            shutil.copyfile(video_src, final)
    # audit on final path
    audit_res = audit_video(final) if audit else None
    info = probe_video(final)
    recipe.update({"file": str(final), "sha256": sha256_file(final), "audit": audit_res, "info": info})
    (out_dir / f"{stem}.json").write_text(json.dumps(recipe, ensure_ascii=False, indent=2) + "\n")
    return recipe


def list_exports(run_id: str | None = None) -> list[dict]:
    out = []
    if not EXPORTS.is_dir():
        return out
    for d in sorted(EXPORTS.iterdir()):
        if not d.is_dir() or (run_id and run_id not in d.name):
            continue
        for meta in sorted(d.glob("*.json")):
            j = _load_json(meta, {}) or {}
            mp4 = meta.with_suffix(".mp4")
            if not mp4.is_file():
                continue
            out.append({"run_id": d.name, "name": meta.stem, "file": str(mp4), "meta": str(meta),
                        "sha256": j.get("sha256"), "duration": j.get("duration"),
                        "zoom": j.get("zoom"), "sound": j.get("sound"),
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
        ap.add_argument("--sound", action="store_true")
        ap.add_argument("--no-audit", action="store_true")
        a = ap.parse_args(sys.argv[2:])
        z = None
        if a.zoom and a.zoom != "none":
            z = json.loads(a.zoom)
        res = render_variant(a.run, a.master, a.name, z, a.sound, audit=not a.no_audit)
        print(json.dumps(res, ensure_ascii=False, indent=2))
