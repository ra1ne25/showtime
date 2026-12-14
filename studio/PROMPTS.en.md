# Showtime Studio with an AI agent

[Русский](PROMPTS.md) · [Installation and gallery guide](GUIDE.en.md)

After installing Studio, run this command from the repository root to get the executable and script paths for your local stdio MCP client.

```sh
printf '%s\n' "$PWD/studio/.venv/bin/python" "$PWD/studio/mcp_server.py"
```

Use the first line as the command and the second as its only argument. Name the server `showtime-studio`. Reload the client to discover the seven tools below.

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

> Use the stationary master of demo and its original stage files. Create a new variant with a vertical gradient from #10203A to #365A78. Keep the camera still and sound off. Return the gallery link and audit result. If the stage files are missing, tell me which files are needed.

### Diagnose an empty gallery

> Run doctor, get_folders and list_works without filters. Count projects, videos and exports separately. Report any error text. If no projects appear, ask where run.json is located. Leave settings unchanged and skip rendering.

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

Use the exact `run_id` from the list. Omit `name` for a new filename. Reusing an explicit name replaces the existing variant.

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
- Use `first-centered` for a centered first close-up followed by tap tracking, `centered` for a fixed center, or `target` to follow every tap.
- Enable `sound` for synthesized audio. Choose `soft` (default), `minimal` (taps only) or `ui-click` (original effects). Volume ranges from 0 to 1 and defaults to 1.
- For a standard stationary master with its original stage files, use a solid color such as `#10203A`, a top-to-bottom gradient as shown below, or an absolute PNG or JPEG path such as `/Users/you/Pictures/studio.png`. Omit `background` to keep the original.

```json
{"name":"render_variant","arguments":{"run":"demo","background":"#10203A:#365A78","zoom":false,"sound":false}}
```

Check `audit.passed` and `audit.failures` even after a successful tool call. Share `file` and `gallery_url` for comparison or `preview_media` for direct playback. If the gallery cannot start, report `preview_error` alongside the completed file path.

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
