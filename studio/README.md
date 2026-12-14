# showtime studio — post-production MCP + preview gallery

Add-on for [showtime](https://github.com/mishanaer/showtime): turn a finished showtime run into
share-ready variants and preview them in the browser.

Built on top of upstream showtime (fork of `mishanaer/showtime`); the original skill, scripts and
manifests stay untouched. Studio only reads a run directory (`~/showtime-runs/<run>`) and writes its
variants to `studio/exports/<run>/`.

## What it does

- **Springy tap-zoom camera** (`render_variant` with `zoom`): the phone sits full-frame, then snaps
  forward to a close-up exactly on the tap (`zoom` 1.42× by default, ease-out-cubic in ~0.54 s),
  holds through the UI response (~1.1 s) and eases back out (~0.6 s) to show the result. Focus modes:
  `first-centered` (first tap zooms around the screen centre — the phone never shifts sideways;
  later taps zoom toward the tapped control), `centered` (always centre), `target` (always toward
  the control). Tap times and points come from the run's edited `events.json` and stage geometry.
- **UI sound design** (`sound: true`): synthesized stereo AAC track — a short resonant click on every
  tap plus falling/rising band-passed noise whooshes on zoom-in / zoom-out. No external audio assets.
- **Delivery audit** (`audit_video`): runs showtime's `render_quality.py` (60 fps cadence, dimensions,
  H.264 yuv420p, no extra streams, blank/static content) on any MP4.
- **Preview gallery** (`preview_url`): a small local web UI listing every run master and rendered
  variant as a playable video with recipe chips (zoom, sound, audit status, SHA, size).

## Install

```sh
cd studio
uv venv --python 3.12 .venv          # or python3.12 -m venv .venv
uv pip install --python .venv/bin/python -r requirements.txt
```

Requires the upstream showtime checkout (this repo) with its `.venv` and `ffmpeg`/`ffprobe`
(see `docs/install.md` in the repo root). Runs are discovered in `~/showtime-runs/` (override with
`SHOWTIME_RUNS`).

## MCP server

`studio/mcp_server.py` is a stdio MCP server (newline-delimited JSON-RPC, no extra SDK needed).

Example OpenCode config (`~/.config/opencode/opencode.json`):

```json
{
  "mcp": {
    "servers": {
      "showtime-studio": {
        "type": "local",
        "command": ["/Users/you/showtime/studio/.venv/bin/python", "/Users/you/showtime/studio/mcp_server.py"],
        "timeout": 600000
      }
    }
  }
}
```

Tools:

| Tool | Purpose |
| --- | --- |
| `list_works` | Runs (masters, raw takes) and rendered variants with duration, resolution, audio, audit status. |
| `render_variant` | Render a variant: `run`, optional `master`, `name`, `zoom` (object/true/false), `sound` (bool), `audit` (bool). Returns path, SHA-256, audit summary and preview URL. |
| `audit_video` | `render_quality.py` delivery audit for an arbitrary MP4 path. |
| `preview_url` | Start the local gallery if needed and return its URL (`http://127.0.0.1:8765/`), optionally open it. |

Example call:

```json
{"name": "render_variant", "arguments": {"run": "finflow-year-review-2026", "name": "taps-center-sound",
  "zoom": {"zoom": 1.42, "focus": "first-centered"}, "sound": true}}
```

## Preview gallery

```sh
studio/.venv/bin/python studio/server.py --port 8765 --open
```

or simply call the `preview_url` MCP tool. The page polls `/api/works` every 4 s, plays MP4s from
`/media?p=<path>` with HTTP Range support, and shows the recipe that produced each variant
(JSON sidecars next to the MP4 in `studio/exports/<run>/`).

## CLI

```sh
studio/.venv/bin/python studio/studio_core.py list
studio/.venv/bin/python studio/studio_core.py render finflow-year-review-2026 \
    --name taps-center-sound --zoom '{"zoom":1.42,"focus":"first-centered"}' --sound
```

## Notes

- ffmpeg 9 removed `-vsync`, which upstream `render_quality.py` still passes; studio installs a
  tiny PATH shim (`studio/bin/ffmpeg`, generated on demand) around it for audits.
- The gallery binds to `127.0.0.1` only and serves only MP4/PNG/JPEG/GIF files.
