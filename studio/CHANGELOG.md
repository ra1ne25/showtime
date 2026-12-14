# Changelog

## 1.0.0

First release of Showtime Studio.

- Gallery with master/variant comparison, frame preview, transparent PNG export, backgrounds, tap-zoom camera and synthesized UI sound.
- **Новое видео**: choose a simulator and app, write a scenario, create a Studio project, open the app (Simulator.app, or Device Hub on Xcode 27) and record a manual draft.
- MCP server with `doctor`, `get_folders`, `set_folders`, `list_works`, `render_variant`, `export_png`, `audit_video` and `preview_url`.
- One version number (`studio/version.py`) shared by the gallery, MCP `serverInfo` and `server.py --version`; `/api/health` reports it.
- Draft recordings that contain fewer than two frames are rejected with a clear message instead of being published.
- Drafts are published with a rename fallback on volumes without hard links.
- Gallery server returns JSON for unexpected GET errors, serves a favicon and rotates `server.log` at 2 MB (`server.log.old`).
- The gallery shows a readable message when the server is stopped or returns a non-JSON reply.
- Audit no longer leaves temporary directories behind when the remux or audit fails; a stopped encoder reports a clear error.
- `doctor.py --help` no longer runs the checks first. `studio_core.py render --zoom` explains invalid JSON.
- Tests that need the upstream showtime checkout skip with a reason when it is missing.
- Tests isolate runs, exports and the ffmpeg shim in temporary folders instead of the working folders.
- Projects: a run folder also holds `studio-brief.json`, `draft-*.mp4`, `studio/activity.jsonl` (event feed) and `studio/feedback.json` (the person's notes and decisions). The local API exposes them under `POST /api/workspace/<action>` (`list`, `get`, `prompt`, `log`, `feedback`, `resolve`).
- The gallery is organised like a design tool: a permanent left sidebar (**+ Новое видео**, **Все проекты**, recent projects, **Папки**, **Диагностика**), a project home with cards, and a project page instead of a pop-up. The video editor always works inside one project, variants are nested under their source, a pinned note to a frame is one click (**Замечание**), and the browser Back button works. `?video=` and `?project=` links open the right screen.
- Files are marked by role: **Готовый билд** (`showtime.mp4`), **Черновик** and variants nested under their source. Technical files (rehearsals, `raw.mp4`, edited captures) sit in a collapsed group.
- The project page has a **Решения** tab with the decisions the person gave an agent in chat (quote, accepted file and checksum). They are not approvals.
- Every prompt for an agent (**Продолжить с ИИ** and **Задание для ИИ**) starts with an MCP check: the agent must see the `showtime-studio` tools, otherwise it stops and tells the user the exact `claude mcp add` command for this machine. The project prompt now carries the project id for `get_project`, and no longer offers reading `run.json` instead of the tool.
- Camera mode **Статика: без движения** (`focus: "static"`): one constant centered close-up for the whole video, no movement toward taps, no tap file needed. In the editor it is the only camera mode for projects without `events.json`.
- The editor no longer offers camera, click sound or backgrounds that the project cannot render (no `events.json` / stage geometry) and explains why instead of showing a broken preview.
- Project page in the gallery (**Проекты**, or `?project=<id>`): stage stepper, next step, blocker banner, files, event feed, notes pinned to a video time, decisions in the person's own words and **Продолжить с ИИ** (RU/EN prompt). It refreshes every 4 seconds. The wizard opens it after **Создать проект** and asks **Данные в кадре**.
- Brief field `data_policy` (`demo`, `current` or `ask`) says which account data may appear on screen. Without it, the project is treated as `ask`.
- MCP tools `list_projects`, `get_project` (start here), `project_log` (`info`, `progress`, `question`, `blocked`, `done`, `error`) and `resolve_feedback`. Studio never creates approvals.
- MCP tool `record_decision`: decisions the person made in chat (data account, accepted file with its SHA-256, project preferences) are kept with their quote and shown in the continuation prompt, together with typed decisions that were already closed.
- The ffmpeg shim finds the real `ffmpeg` on PATH when it runs. Its script no longer contains a machine path.
