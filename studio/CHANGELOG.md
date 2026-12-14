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
