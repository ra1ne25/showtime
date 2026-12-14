# Showtime Studio

Create a video from scratch in the browser: pick a simulator and app, write a scenario, record a manual draft and hand a ready brief to an agent.

**Showtime Studio** · [English guide](GUIDE.en.md) · [AI prompts](PROMPTS.en.md) · [Инструкция](GUIDE.ru.md) · [Промпты для ИИ](PROMPTS.md)

Create a new edit of a finished [showtime](https://github.com/mishanaer/showtime) video
from the local browser gallery or an MCP agent. The gallery interface is in Russian.
The source run stays intact.

## Quick start

Run these commands from the repository root on macOS or Linux. Set up
[upstream showtime](../docs/install.md) first, including its root `.venv`.
Studio uses Python 3.10+ (3.12 recommended) and FFmpeg with ffprobe, libx264 and AAC.

```sh
./studio/setup.sh   # install into studio/.venv using uv or python3 + pip
./studio/start.sh   # check dependencies and open or reuse the local gallery
```

The installer leaves system packages and the upstream environment alone.
Run `python3 studio/doctor.py` for diagnostics before installation or
`studio/.venv/bin/python studio/doctor.py --json` to check the actual runtime.
Exit code 1 means a required check failed. An empty run library is a warning.
On macOS, `brew install ffmpeg` supplies the media tools.

Use **Папки** → **Обзор** to browse project and export folders. Select **Проект**
and a project MP4 in **Исходник**. Start with `showtime.mp4`. Zoom requires
1920 × 1920 at 60 fps. Set 1× to disable camera movement. Tap effects use edited
events and `stage/geometry.json`. Audio synthesis replaces the soundtrack.

Use the time slider in **Предпросмотр** to inspect a frame with effects.
Switch to **Видео** to play the selected file. Click **Создать вариант** to render.
Each browser render gets a new filename. **Показать мастер** compares at the same
playback time. **Копировать ссылку** creates a local link containing the file path.
Use **Скачать MP4** to get the video for sharing.

For a transparent still from the project-root `showtime.mp4`, choose **Фон** →
**Прозрачный**, select a time in **Предпросмотр**, then click **Скачать PNG**.
The 1920 × 1920 RGBA image preserves transparency. The checkerboard appears only in the preview.

Use **Новое видео** to create a video from scratch: choose a simulator (boot it if needed),
pick an installed app, describe the scenario, framing and recording limit, and create a Studio project.
The project page then offers **Записать вручную**: **Открыть приложение** launches the app (opens Simulator.app for the UDID, or on Xcode 27 Device Hub via `devices://device/open?id=<UDID>`) and **Начать запись**
records a manual draft of the whole simulator screen (with a warning, live timer and Stop button that
stays available after closing the dialog or reloading the page; auto-stop at the limit). The draft
`draft-*.mp4` is a rough draft, not an approved showtime take. **Продолжить с ИИ** on the project page
builds an RU/EN brief with `SKILL.md`, `run.json`, `studio-brief.json`, app, simulator and scenario paths.
The gallery server exposes these steps as `POST /api/production/<action>` (`devices`, `apps`, `boot`,
`projects`, `create`, `launch`, `record`, `status`, `stop`), locks folder changes while recording and
runs `capture.shutdown()` on normal exit and SIGTERM.

Use **Открыть MP4** to watch a standalone file outside a project. Direct effects rendering
requires a project. In the video editor open **Задание для ИИ**, choose RU or EN and a task, check the local paths,
then edit and copy the prompt to your agent. Studio sends nothing automatically.

A **project** is one folder (run) in the runs folder. It holds `run.json` (status and next step, written by upstream
`scripts/showtime_run.py`), `studio-brief.json`, `draft-*.mp4`, `studio/activity.jsonl` and `studio/feedback.json`. People and
agents work in the same folder. The gallery opens on the project home (cards, status, notes) with a sidebar: **Новое видео**, **Все проекты**, recent projects, **Папки**, **Диагностика**. Open a project card (or `?project=<id>`) for the project page: stage stepper, the next step, videos with their variants nested under the source, notes, events and **Продолжить с ИИ**. **Открыть в редакторе** opens the project's videos only; a note pinned to a frame is left from the editor with **Замечание**. Scenarios are in [GUIDE.en.md](GUIDE.en.md#projects-and-scenarios).

For a foreground server run `studio/.venv/bin/python studio/server.py --open`
and stop with Ctrl+C. Restart older servers after upgrading. The detached server
logs to `studio/server.log` (rotated to `server.log.old` at 2 MB). Use absolute paths for directory overrides.

| Variable | Default |
| --- | --- |
| SHOWTIME_RUNS | ~/showtime-runs |
| SHOWTIME_STUDIO_EXPORTS | studio/exports |
| SHOWTIME_STUDIO_BIN | studio/bin |
| SHOWTIME_STUDIO_PORT | 8765 |

## Agent workflow

1. Call `doctor` and resolve reported errors. This tool works without NumPy or Pillow.
2. Use `list_works` to identify the exact run and master.
3. Call `render_variant`. Omit `name` for an automatic name. An explicit name replaces that variant.
4. Check `audit.passed` and `audit.failures`. For AAC output, the audit checks a lossless video-only remux. Audio metadata is reported separately. Share `gallery_url` for comparison or `preview_media` for playback. If startup fails, return `file` and `preview_error`.

For a project, call `get_project` first. Move the status with `scripts/showtime_run.py note`, write events with `project_log`
and close the person's notes with `resolve_feedback`. Studio never creates approvals; a decision the person typed is
only a quoted source for `review_gate.py`.

## What it does

- **Background** — open **Фон** for palettes, HEX fields, a gradient angle and a color swap
  button, or select a PNG/JPEG. Requires `showtime.mp4`, a stationary device and the original
  stage geometry, device layer and screen mask. MCP accepts `#37345d:#d39596` for a
  top-to-bottom gradient or `#37345d:#d39596@135` for a CSS angle of 135°.
- **Sound preview** — choose soft taps with subtle camera movement (`soft`), taps only (`minimal`)
  or the original effects (`ui-click`). Adjust `volume` from 0 to 1 and click **Прослушать**.

- **Springy tap-zoom camera** (`render_variant` with `zoom`): the phone sits full-frame, then snaps
  forward to a close-up exactly on the tap (`zoom` 1.42× by default, ease-out-cubic in ~0.54 s),
  holds through the UI response (~1.1 s) and eases back out (~0.6 s) to show the result. Focus modes:
  `first-centered` (first tap zooms around the screen centre — the phone never shifts sideways;
  later taps zoom toward the tapped control), `centered` (always centre), `target` (always toward
  the control), `static` (one constant centred close-up for the whole video: no movement, no easing,
  works even when the run has no tap events). Tap times and points come from the run's edited `events.json` and stage geometry.
- **UI sound design** (`sound: true`): synthesized stereo AAC track — a short resonant click on every
  tap plus falling/rising band-passed noise whooshes on zoom-in / zoom-out. No external audio assets.
- **Delivery audit** (`audit_video`): runs showtime's `render_quality.py` (60 fps cadence, dimensions,
  H.264 yuv420p, no extra streams, blank/static content) on any MP4.
- **Preview gallery** (`preview_url`): a small local web UI listing every run master and rendered
  variant as a playable video with recipe chips (zoom, sound, audit status, SHA, size).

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
| `doctor` | Required packages, binaries, encoders, audit environment and directories with repair hints. |
| `get_folders` | Read the current project and export directories. |
| `set_folders` | Set `runs` or `exports` to existing absolute directories. Browser and MCP share `studio/.folders.json`, which overrides environment defaults. |
| `list_works` | Runs (masters, raw takes) and rendered variants with duration, resolution, audio, audit status. |
| `render_variant` | Render a variant: `run`, optional `master`, `name`, `zoom` (object/true/false), `sound` (bool), `preset`, `volume`, `background`, `audit` (bool). Returns path, SHA-256, audit summary and preview URL. |
| `export_png` | Export one frame from the project-root `showtime.mp4` with stage files. Requires `run` and `time` in seconds. Optional `zoom` accepts a boolean or object. Optional `background` defaults to `transparent` and also accepts a color, gradient or PNG/JPEG path. Returns `file` and `sha256`. |
| `audit_video` | `render_quality.py` delivery audit for an arbitrary MP4 path. |
| `preview_url` | Start the local gallery if needed and return its URL (`http://127.0.0.1:8765/`), optionally open it. |
| `list_projects` | Projects in the runs folder with status, next step, number of open notes and last activity. |
| `get_project` | Whole project state in one call: brief (including `data_policy`), status, next step, artifacts, videos, variants, recent activity, open notes and decisions. Start here. |
| `project_log` | Write an event for the person: `run`, `message` (up to 500 characters) and `kind` (`info`, `progress`, `question`, `blocked`, `done`, `error`). Does not change status or approvals. |
| `resolve_feedback` | Mark a note as handled: `run`, `id` (from `get_project`), optional `note` (up to 500 characters). |
| `record_decision` | Keep what the person decided in chat: `run`, `topic` (`data_policy`, `acceptance`, `preference`), `summary`, `quote` (their words), `value` for `data_policy`, `file` for `acceptance`. Stored in `studio/decisions.json`, repeated in the continuation prompt. Not an approval. |

Example call:

```json
{"name": "render_variant", "arguments": {"run": "finflow-year-review-2026", "name": "taps-center-sound",
  "zoom": {"zoom": 1.42, "focus": "first-centered"}, "sound": true, "preset": "soft", "volume": 0.85, "background": "#37345d:#d39596@135"}}
```

## Preview gallery

```sh
studio/.venv/bin/python studio/server.py --port 8765 --open
```

or simply call the `preview_url` MCP tool. The page polls `/api/works` every 4 s, plays MP4s from
`/media?p=<path>` with HTTP Range support, and shows the recipe that produced each variant
(JSON sidecars next to the MP4 in the configured export folder under `<run>/`).

## CLI

```sh
studio/.venv/bin/python studio/studio_core.py list
studio/.venv/bin/python studio/studio_core.py render finflow-year-review-2026 \
    --name taps-center-sound --zoom '{"zoom":1.42,"focus":"first-centered"}' --sound
```

## Notes

- Version 1.0.0 ([changelog](CHANGELOG.md), [MIT license](LICENSE)). `studio/.venv/bin/python studio/server.py --version` prints it; `/api/health` reports it.
- Draft recordings shorter than a couple of seconds can contain no frames. Studio rejects them with a message; record at least 3 seconds.

- ffmpeg 9 removed `-vsync`, which upstream `render_quality.py` still passes; studio installs a
  tiny PATH shim (`studio/bin/ffmpeg`, generated on demand) around it for audits.
- The gallery binds to `127.0.0.1` only and serves MP4/PNG/JPEG/GIF files under the runs and exports directories.
- Run the tests with `studio/.venv/bin/python -m unittest discover -s studio`.
