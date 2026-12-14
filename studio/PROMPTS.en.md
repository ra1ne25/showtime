# Showtime Studio with an AI agent

[Русский](PROMPTS.md) · [Installation and gallery guide](GUIDE.en.md)

After installing Studio, run this command from the repository root to get the executable and script paths for your local stdio MCP client.

```sh
printf '%s\n' "$PWD/studio/.venv/bin/python" "$PWD/studio/mcp_server.py"
```

Use the first line as the command and the second as its only argument. Name the server `showtime-studio`. Reload the client to discover the eight tools below.

## Generate a prompt in the browser

Open a project and its video in the editor (or **Открыть другой MP4…** for a standalone clip). Click **Задание для ИИ**, choose **EN** or **RU** and a task, then review the local paths and edit the prompt. Copy it into your agent chat. Studio sends nothing automatically. The agent needs access to the referenced files. Direct effects rendering in Studio requires a project.

## Prompts to copy

Replace `demo` with a run ID from `list_works`. Substitute your own paths.

### Check the installation

> Use showtime-studio to run doctor and get_folders. If a dependency is missing, show the recommended repair command. Otherwise, list projects with a showtime.mp4 master and open the gallery with preview_url. Leave rendering for later.

### Change folders

> Set the runs folder to /Users/you/showtime-runs/demo and the export folder to /Users/you/Movies/Studio. Verify both with get_folders, then use list_works to report the master and its duration. Leave existing files in place.

### Make a gentle close-up

> Render a new variant of demo. Zoom to 1.25×, center the first tap and follow the remaining taps. Use soft sound at 55% volume. Let Studio generate the filename and run the audit. Return audit.passed, any failures, the audio stream details, the MP4 path and gallery_url.

### Compare two sound presets

> Create two variants of demo with identical 1.3× zoom and target focus. Use soft for one and minimal for the other. Enable sound at 60% for both. Use automatic filenames, audit both videos and give me two labeled gallery links. Explain which version includes sound during camera movement.

### Change the background

> Use the stationary showtime.mp4 master of demo and its original stage files. Create a new variant with a 135° CSS gradient from #37345d to #d39596. Keep the camera still and sound off. Return the gallery link and audit result. If the stage files are missing, tell me which files are needed.

### Export a transparent frame

> Use export_png on demo at 1.25 seconds with a transparent background and zoom off. Use the showtime.mp4 at the project root. Return the PNG path and SHA-256. If required stage files are missing, list them.

### Diagnose an empty gallery

> Run doctor, get_folders and list_works without filters. Count projects, videos and exports separately. Report any error text. If no projects appear, ask where run.json is located. Leave settings unchanged and skip rendering.

### Continue a project

> Continue the Showtime Studio video project. Project folder: /Users/you/showtime-runs/studio-…, project id: studio-…. Start with get_project. Work only inside the project folder. Do not invent on-screen data: follow data_policy in studio-brief.json. Move the status with scripts/showtime_run.py note, write events with project_log and mark handled notes with resolve_feedback. Do not confirm decisions for me: if there is no decision for the scenario version that was shown, ask.

## MCP examples

After initialization, send one JSON-RPC message per line over stdio. A complete tool call looks like this.

```json
{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"doctor","arguments":{}}}
```

The remaining examples show only the `params` object. Use a distinct request ID for each call.

### Check dependencies and folders

`doctor` works even without NumPy and Pillow. Read `result.structuredContent.ok` and the individual `checks`.

```json
{"name":"doctor","arguments":{}}
```

```json
{"name":"get_folders","arguments":{}}
```

Set one folder or both. Supply absolute paths to existing directories. The runs path can point to a project containing `run.json` or its parent. Use a separate writable export folder.

```json
{"name":"set_folders","arguments":{"runs":"/Users/you/showtime-runs","exports":"/Users/you/Movies/Studio"}}
```

### Find a master

Use empty arguments for the entire library or `{"run":"demo"}` to filter by project.

```json
{"name":"list_works","arguments":{}}
```

### Render a variant

Use the exact `run_id` from the list. Set `master` to the project-relative MP4 path from `videos[].id`. Zoom requires 1920 × 1920 video at 60 fps. Omit `name` for a new filename. Reusing an explicit name replaces the existing variant.

```json
{
  "name": "render_variant",
  "arguments": {
    "run": "demo",
    "master": "showtime.mp4",
    "zoom": {"zoom": 1.25, "focus": "first-centered", "in_lead": 0.54, "hold": 1.1, "out": 0.6},
    "sound": true,
    "preset": "soft",
    "volume": 0.55,
    "audit": true
  }
}
```

- Set `zoom` to `false` to keep the camera still or `true` for the 1.42× default. In the object form, the zoom factor ranges from 1 to 4. Lead, hold and exit times are in seconds, each from 0 to 60.
- Use `first-centered` for a centered first close-up followed by tap tracking, `centered` for a fixed center, `target` to follow every tap, or `static` for one constant centered close-up with no movement (works without a tap file).
- Enable `sound` for synthesized audio. Choose `soft` (default), `minimal` (taps only) or `ui-click` (original effects). Volume ranges from 0 to 1 and defaults to 1.
- Background replacement only works on `showtime.mp4` with a stationary device and the original stage files. Use a solid color such as `#10203A`, a gradient or an absolute PNG or JPEG path such as `/Users/you/Pictures/studio.png`. A gradient like `#37345d:#d39596` runs top to bottom. Append `@135` for a CSS angle of 135° (down and right). Omit `background` to keep the original.

```json
{"name":"render_variant","arguments":{"run":"demo","background":"#37345d:#d39596@135","zoom":false,"sound":false}}
```

Check `audit.passed` and `audit.failures` even after a successful tool call. Share `file` and `gallery_url` for comparison or `preview_media` for direct playback. If the gallery cannot start, report `preview_error` alongside the completed file path.

### Export a single PNG

`export_png` uses only the project-root `showtime.mp4` and its original stage files. Supply `run` and `time` in seconds within the clip. Optional `zoom` takes a boolean or the same settings object as `render_variant`. The default `background` is `"transparent"`. You can also use a solid color, a gradient or an absolute PNG/JPEG path.

```json
{"name":"export_png","arguments":{"run":"demo","time":1.25,"zoom":false,"background":"transparent"}}
```

Read `file` and `sha256` from the result. The 1920 × 1920 RGBA PNG keeps transparency. The browser checkerboard is a preview aid only.

### Audit an existing MP4

Use the exact path returned in `file`. Studio writes an audit report next to the video.

```json
{"name":"audit_video","arguments":{"path":"/Users/you/Movies/Studio/demo/example.mp4"}}
```

### Open the gallery

Set `open` to `false` to get the local URL without opening a browser window.

```json
{"name":"preview_url","arguments":{"open":true}}
```

### Continue a Studio brief

The **Продолжить с ИИ** button on the project page hands the brief to an agent with paths to `SKILL.md`, `run.json`, `studio-brief.json`, the app, simulator and scenario. The agent continues in the project folder. The brief and a manual `draft-*.mp4` are not an approved final take: follow `docs/showtime-execution.md` and `docs/review-workflow.md`, get the scenario approved and never fake approvals.
