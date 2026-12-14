# Showtime Studio · English guide

[Русский](GUIDE.ru.md) · [Agent prompts and MCP examples](PROMPTS.en.md) · [Studio overview](README.md)

Studio creates variants of a finished showtime recording. You can edit in a local browser or ask an MCP agent to render the same settings. To record your first iOS demo, follow the [showtime recording guide](../docs/install.md) using this fork's checkout.

## Install

For a fresh installation, clone the branch containing Studio. If you already have this branch, start in the repository root and skip the clone.

```sh
git clone --branch studio-mcp https://github.com/ra1ne25/showtime.git ~/showtime-studio
cd ~/showtime-studio
```

Use Python 3.12 and FFmpeg with ffprobe, libx264 and AAC. On macOS you can install them with `brew install python@3.12 ffmpeg`. On Linux, use your distribution's packages.

If the root `.venv` is missing, create it for showtime's delivery audit.

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Install Studio into its own `studio/.venv` and open the gallery.

```sh
PYTHON=python3.12 ./studio/setup.sh
./studio/start.sh
```

Setup uses uv when available and falls back to pip. Start opens or reuses the gallery at [127.0.0.1:8765](http://127.0.0.1:8765/) by default. For a foreground session, run `studio/.venv/bin/python studio/server.py --open` instead and stop with Ctrl+C.

## Choose folders

Open **Папки** (Folders) → **Обзор** (Browse). Navigate through the directories and choose the project folder. Repeat for the export folder, then click **Сохранить** (Save). You can also enter absolute paths to existing folders.

- **Runs** can point to one project containing `run.json` or its parent containing several projects.
- **Exports** should point to a separate writable folder. Studio groups variants by run ID inside it.

For example, use `/Users/you/showtime-runs` and `/Users/you/Movies/Studio`. Saved choices in `studio/.folders.json` take priority over `SHOWTIME_RUNS` and `SHOWTIME_STUDIO_EXPORTS`. The browser and agent share these settings for the same checkout. Changing folders leaves existing files in place. The defaults are `~/showtime-runs` and `studio/exports`.

A finished project typically looks like this.

```text
showtime-runs/
└── demo/
    ├── run.json
    ├── showtime.mp4
    ├── edit/events.json
    └── stage/
        ├── geometry.json
        ├── device-layer.png
        └── screen-mask.png
```

For zoom or sound, Studio reads edited tap events from `artifacts.events` in `run.json`, then tries `edit2/events.json` and `edit/events.json`. The screen rectangle in `stage/geometry.json` maps taps onto the video. Keep those files with the master.

## Create a video from scratch

The **+ Новое видео** (New video) button in the left sidebar opens the wizard; it is always available, even with no projects.

1. **Новый проект** (New project) tab: choose an iOS simulator (a running one is marked «запущен»). For a shut-down device click **Запустить симулятор** and wait for it to boot; **Обновить** refreshes the list.
2. When the simulator is running its installed apps load; filter by name or bundle ID. Optionally set the app source folder with **Обзор**.
3. Fill **Название проекта** (title) and **Что показать в видео** (scenario: starting screen, taps, visible result), choose framing and the recording limit, then click **Создать проект**. Studio creates a `studio-…` folder in the runs folder with `run.json`, `studio-brief.json` and status `planning`. A project cannot be created inside another project.
4. The project page opens after creation. **Записать вручную** (Record manually) in the next-step block shows the device, app, scenario text and project path.
5. **Открыть приложение** (Open app) launches the app on the chosen simulator. Studio locates Simulator.app from the active Xcode (`xcode-select -p`) and opens it for that UDID; Xcode 27 replaces it with Device Hub and opens the selected simulator through the deep link `devices://device/open?id=<UDID>`. If neither window app is present, the app still launches via `simctl launch` and success is confirmed by the running process — an opened window alone is not treated as a launch.
6. **Начать запись** (Start recording) first warns that the whole simulator screen is captured, without microphone. Click **Подтвердить запись** (Confirm). The dialog closes and a bottom bar shows a timer and **Остановить запись** (Stop); it stays available after closing the dialog and after reloading the page. Recording stops automatically at the limit. Folders cannot be changed while recording.
7. The `draft-*.mp4` appears in the project and opens in the gallery. It is only a manual draft, not an approved final showtime take.
8. **Продолжить с ИИ** on the project page generates an RU/EN brief with paths to `SKILL.md`, `run.json`, `studio-brief.json`, the app, simulator and scenario. The agent continues inside the created project folder following `docs/showtime-execution.md` and `docs/review-workflow.md` without faking approvals, and checks AXe and FFmpeg 9 compatibility through `studio/bin`.

## Open a standalone MP4 and prepare an AI task

Click **Открыть MP4** (Open MP4) to select a local file outside a project. You can watch the clip and prepare instructions for an agent even if your library is empty. Rendering effects directly in Studio requires a showtime project.

Open a video in the editor and click **Задание для ИИ** (AI task), choose **RU** or **EN**, then select a task. Check the local paths, edit the text and copy it to the clipboard. Studio sends nothing automatically. Paste the instructions into a chat with an agent that has access to the files. The clipboard contains only text.

## Projects and scenarios

A project is one folder (run) in the runs folder. Everything about it lives there, so a person and an agent can pick it up without a shared chat.

| File | Written by | Contents |
| --- | --- | --- |
| `run.json` | upstream `scripts/showtime_run.py` (Studio calls it when it creates a project) | Status and next step. Studio does not edit it afterwards. |
| `studio-brief.json` | Studio | Title, scenario, device, app, layout, duration, optional `app_path` and `data_policy`. |
| `draft-*.mp4` | Studio, from a manual recording | Rough draft, not an approved take. |
| `studio/activity.jsonl` | Studio, the local API and agents (`project_log`) | Event feed. Older lines are dropped above 512 KB, and the last 500 are kept. |
| `studio/feedback.json` | Studio, from the person's notes | Notes and decisions with status `open` or `done`. |

Status moves in this order: `planning` → `preparing` → `ready-to-record` → `recorded` → `editing` → `rendered` → `delivered`.

The gallery opens on the projects screen: one card per project with its status, a progress bar, the next step, open notes and the last event, plus a **+ Новое видео** card and a search box. A permanent left sidebar holds **+ Новое видео**, **Все проекты** (All projects), recent projects, **Папки** (Folders) and **Диагностика** (Diagnostics). There is no global media library: videos always open inside their project. Open a project from its card, or by link: `http://127.0.0.1:8765/?project=<id>`. The project page shows the stage stepper, a next-step block with the main actions (**Открыть в редакторе**, **Записать вручную**), a blocker banner, the project's videos (variants nested under their source), notes and events in tabs, and **Продолжить с ИИ**, which builds a ready prompt in RU or EN. The editor opens from a project: the list on the left holds only that project's videos, and breadcrumbs lead back. The browser's Back button works like in a normal app. It refreshes every 4 seconds while it is open. The same data is available to agents through MCP tools and to scripts through the local API: JSON `POST` requests from this computer only, at `/api/workspace/<action>`.

| Action | Body | Result |
| --- | --- | --- |
| `list` | none | All projects. |
| `get` | `{"id": "<project>"}` | Full state, the same as `get_project`. |
| `prompt` | `{"id": "<project>", "lang": "ru"}` or `"en"` | A ready prompt for a new agent: folder, open notes, last five events, data policy. |
| `log` | `{"id": "<project>", "message": "..."}` | An event written as `user`. |
| `feedback` | `{"id": "<project>", "text": "...", "kind": "note"}` (or `"decision"`), optional `"at"` (seconds, 0 to 86400) and `"video"` (file name) | A note or decision with status `open`. |
| `resolve` | `{"id": "<project>", "feedback": "<note id>", "note": "optional"}` | Marks the note `done`. |

### 1. Create a project and hand it to an agent

1. Click **+ Новое видео**, fill in the title, scenario, framing, limit and **Данные в кадре**, then click **Создать проект**. The project starts at `planning` and its page opens.
2. On the project page click **Продолжить с ИИ**. Copy the prompt into an agent that can read the project folder. Alternatively, give the agent the project id and tell it to call `get_project`.

### 2. Watch the agent work

The agent writes short events with `project_log`, such as what it is doing, a question or a blocker. They appear in the **События** feed on the project page; a blocker shows as a red banner until the agent reports progress. The file is `studio/activity.jsonl`, and `get_project` returns the same events in `activity`.

### 3. Come back later or change agents

Nothing depends on the previous chat. Call `get_project` from any MCP client, or request `prompt` through the API for a ready continue prompt. Paste it into the new agent. The agent moves the status with `scripts/showtime_run.py note`, writes events with `project_log` and closes notes with `resolve_feedback`.

Decisions you make in chat (which account to show, whether the video is accepted, lasting preferences) are saved by the agent with `record_decision` together with your words. They live in `studio/decisions.json` and appear in the continue prompt. They are not approvals.

### 4. Leave a note at a moment in the video

Open the video in the editor, stop on the frame, click **Замечание**, write the note and save: it is pinned to the frame and the project shows a «Кадр … — перейти» (jump to frame) link. General notes and decisions are written on the project page. Through the API send a `feedback` request with `kind: "note"`, the text, `at` in seconds and the video file name (for example `draft-….mp4`). The note stays `open` until an agent calls `resolve_feedback` or the person marks it `done` through `resolve`.

### 5. Record a decision on a scenario

Studio does not approve anything. On the project page choose **Моё решение** in the form (or send a `feedback` request with `kind: "decision"`). The person's words are stored as typed. The agent may quote them as the source (`source: "Showtime Studio project"`, reference: the note id). It still records the real approval with `review_gate.py`, and only for the scenario version that was shown (`manifest_sha256`). If there is no decision for that version, the agent asks the person.

### 6. Check which data appears on screen

The brief field `data_policy` takes one of three values:

- `demo`: only a demo account with no personal names.
- `current`: the current account as it is. Any save creates a real record.
- `ask`: not decided. The agent asks which account to use before recording, and saves nothing to real data.

The wizard asks this in **Данные в кадре**; the default is `ask`. When the field is missing from an older brief, Studio treats it as `ask`.

## Make and compare a variant

1. Select **Проект** (Project), then pick a project MP4 under **Исходник** (Source). Start with `showtime.mp4`. Zoom requires 1920 × 1920 video at 60 fps. If you use a different clip, check that the edited tap times match the footage.
2. Adjust the zoom slider in **Камера** (Camera). Try 1.25× for a gentle close-up or 1× to leave the camera still. Under **Фокус** (Focus), choose `first-centered` to keep the first tap centered and follow later taps, `centered` to keep every close-up centered, `target` to follow each tap, or `static` («Статика: без движения») for one constant centered close-up for the whole video. `static` never moves toward taps and works even when the project has no `events.json`.
3. Under **Звук** (Sound), choose a preset and adjust volume. Try `soft` at 60%. Click **Прослушать** (Listen) to hear a sample before rendering. Studio replaces the soundtrack with synthesized stereo AAC when sound is enabled.
4. To change the background, open **Фон** (Background). Background replacement requires `showtime.mp4`, a stationary phone and the original `stage/` geometry, device layer and screen mask. Choose a palette or type HEX values. For a gradient, set the CSS angle (0° up, 90° right, 135° down and right, 180° down). Use the swap button to reverse the colors. For an image, enter the absolute path to a PNG or JPEG. Studio crops the image around its center to fill the square canvas. Leave the background unchanged for footage with a moving phone.
5. Switch to **Предпросмотр** (Preview). Move the time slider to see a frame with the current effects at a tap. Switch to **Видео** (Video) to play the selected file.
6. Click **Создать вариант** (Create variant). Each browser render gets a fresh filename. Use **Показать мастер** (Show master) to compare at the same playback time.
7. Use **Скачать MP4** (Download MP4) for sharing. **Копировать ссылку** (Copy link) gives you a local preview link that includes the file path and works on this computer.

| Sound preset in the gallery | What you hear |
| --- | --- |
| Мягкие клики и движение · `soft` (default) | Soft taps with a subtle whoosh during zooms |
| Только мягкие клики · `minimal` | Taps only, even during zooms |
| Классический · `ui-click` | The original click and zoom effects |

The export folder contains the MP4, a JSON recipe and, when audited, an `.audit.json` report. The delivery audit checks the video stream. For files with audio, Studio copies the video stream without re-encoding into a temporary MP4 and reports audio metadata separately. Listen to the result to judge timing and loudness.

## Download a transparent frame

1. Select the `showtime.mp4` file at the project root. Keep the same `stage/` files required for background replacement.
2. Under **Фон** (Background), choose **Прозрачный** (Transparent). Switch to **Предпросмотр** (Preview), move the time slider to the desired frame and adjust the zoom if needed.
3. Click **Скачать PNG** (Download PNG). The result is a single 1920 × 1920 RGBA image. The checkerboard appears only in the preview to mark transparent areas.

For MP4 export, choose the original background, a color, a gradient or a photo.

## Connect an agent

Add a local stdio MCP server named `showtime-studio` in your agent's settings. Replace the example checkout path with your own. This example uses a client with separate command and argument fields.

```json
{
  "mcpServers": {
    "showtime-studio": {
      "command": "/Users/you/showtime-studio/studio/.venv/bin/python",
      "args": ["/Users/you/showtime-studio/studio/mcp_server.py"]
    }
  }
}
```

For clients with a single command array, put the Python executable first and the script second. Allow enough time for encoding, for example 600 seconds. In Claude Code one command does it: `claude mcp add --scope user showtime-studio -- <python> <path to studio/mcp_server.py>` (the gallery prints your exact command in every prompt it generates). Reload the client and ask it to run `doctor`, then `get_folders` and `list_works`. Every prompt Studio hands to an agent starts with a connection check: if the `showtime-studio` tools are missing from the session, the agent stops, tells you and shows this command instead of working around MCP. See [ready-to-use prompts](PROMPTS.en.md).

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Setup stops | Run `python3 studio/doctor.py` before installation or `studio/.venv/bin/python studio/doctor.py --json` afterward. Follow the repair hints. |
| The gallery is empty | Check **Папки** and locate the project's `run.json`. An empty library produces a warning. |
| The gallery shows old controls | Restart the previous Studio server after upgrading. Check `studio/server.log` for startup errors. |
| The default port is busy | Run `SHOWTIME_STUDIO_PORT=8766 ./studio/start.sh`. Set the same variable for your MCP process. |
| No simulator window opens | Studio looks for Simulator.app in the active Xcode, and on Xcode 27 uses Device Hub (`devices://device/open?id=<UDID>`). If the window does not appear, the app still launches and records through `simctl`, and launch is confirmed by the running process. Check **Диагностика → AXe**. |
| Recording error | Make sure the simulator is booted and the app is open. Do not stop within the first seconds: `simctl` may not have written frames yet, and Studio rejects a draft with fewer than two frames. Check `studio/server.log` and retry. |
| A render finishes but fails audit | Inspect `audit.failures` and the report path. Check the master's frame rate, dimensions and codec. |
