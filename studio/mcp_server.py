#!/usr/bin/env python3
"""showtime-studio MCP server (stdio, newline-delimited JSON-RPC).

Exposes showtime post-production to agents:
  doctor             check Studio prerequisites without loading the renderer
  get_folders        show the current run and export directories
  set_folders        choose existing directories for runs and exports
  list_works         runs, masters and rendered variants with metadata
  render_variant     springy tap-zoom camera and/or synthesized UI sound on a run's master
  export_png         export a full-resolution still with optional alpha
  audit_video        run showtime's render_quality.py delivery audit on any MP4
  preview_url        ensure the local preview gallery is running; return its URL
  list_projects      projects with status, next step and open user notes
  get_project        one call with the whole project state (start here)
  project_log        write an event into the project's activity feed
  resolve_feedback   mark a user note as handled
  record_decision    keep what the user decided in chat, with the quote

Run: python mcp_server.py   (needs numpy + pillow, see studio/requirements.txt)
"""
from __future__ import annotations

import json
import re
import sys
import traceback
import tempfile
from pathlib import Path
from urllib.parse import quote, urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent))

from version import VERSION
SUPPORTED_PROTOCOLS = ["2025-06-18", "2025-03-26", "2024-11-05"]

TOOLS = [
    {
        "name": "doctor",
        "description": "Check local Studio prerequisites and report missing dependencies before rendering.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "get_folders",
        "description": "Return Studio's configured run and export directories.",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "set_folders",
        "description": "Change Studio's run directory, export directory, or both. Supply absolute paths to existing directories.",
        "inputSchema": {"type": "object", "properties": {
            "runs": {"type": "string", "description": "Directory containing showtime runs."},
            "exports": {"type": "string", "description": "Destination directory for rendered variants."}},
            "minProperties": 1, "additionalProperties": False},
    },
    {
        "name": "list_works",
        "description": "List showtime runs (masters, raw takes) and studio-rendered variants with duration, resolution, audio and audit status.",
        "inputSchema": {"type": "object", "properties": {
            "run": {"type": "string", "description": "Optional run id or directory to filter by."}}, "additionalProperties": False},
    },
    {
        "name": "render_variant",
        "description": "Render a post-production variant of a showtime run's finished master: optional springy 'jump forward to the tap' camera (close-up centred or on the tapped control, holds, eases back out) and/or synthesized UI clicks + whoosh sound design. Returns the output path, preview URL and audit result.",
        "inputSchema": {"type": "object", "properties": {
            "run": {"type": "string", "description": "Run id or path, e.g. 'finflow-year-review-2026'."},
            "master": {"type": "string", "description": "Master video relative to the run dir (default showtime.mp4)."},
            "name": {"type": "string", "description": "Variant name (file stem in the configured export folder for this run)."},
            "zoom": {"type": ["object", "boolean", "null"], "description": "false/null = no camera move; true = defaults; focus 'static' = one constant centred close-up for the whole video (no movement, works without tap events); object: {zoom:1.42, focus:'first-centered'|'centered'|'target'|'static', in_lead:0.54, hold:1.1, out:0.6}.", "properties": {
                "zoom": {"type": "number", "minimum": 1, "maximum": 4}, "focus": {"type": "string", "enum": ["first-centered", "centered", "target", "static"]},
                "in_lead": {"type": "number", "minimum": 0, "maximum": 60}, "hold": {"type": "number", "minimum": 0, "maximum": 60}, "out": {"type": "number", "minimum": 0, "maximum": 60}},
                "additionalProperties": False},
            "background": {"type": "string",
                           "pattern": r"^(#[0-9A-Fa-f]{6}(:#[0-9A-Fa-f]{6}(?:@[+-]?[0-9]+(?:[.][0-9]+)?)?)?|/.+\.([Pp][Nn][Gg]|[Jj][Pp][Ee]?[Gg]))$",
                           "description": "For a static showtime master with stage files, use #RRGGBB, a #RRGGBB:#RRGGBB gradient with optional CSS angle in degrees (@135, default 180) or an absolute PNG/JPEG path."},
            "sound": {"type": "boolean", "description": "Add synthesized tap clicks and zoom whooshes (AAC stereo).", "default": False},
            "preset": {"type": "string", "enum": ["soft", "minimal", "ui-click"], "default": "soft",
                       "description": "Sound design preset when sound is enabled."},
            "volume": {"type": "number", "minimum": 0, "maximum": 1, "default": 1.0,
                       "description": "Volume of synthesized effects, from silent (0) to full (1)."},
            "audit": {"type": "boolean", "description": "Run showtime render_quality.py on the result (default true).", "default": True}},
            "required": ["run"], "additionalProperties": False},
    },
    {
        "name": "audit_video",
        "description": "Run showtime's render_quality.py delivery audit (60 fps cadence, dimensions, codec, format, static/blank content) on an MP4 and return the summary.",
        "inputSchema": {"type": "object", "properties": {
            "path": {"type": "string", "description": "Absolute path to the MP4."}}, "required": ["path"], "additionalProperties": False},
    },
    {
        "name": "preview_url",
        "description": "Ensure the local showtime-studio preview gallery is running and return its URL. The gallery shows every run master and studio variant as a playable video with recipe chips.",
        "inputSchema": {"type": "object", "properties": {
            "open": {"type": "boolean", "description": "Also open it in the default browser.", "default": False}},
            "additionalProperties": False},
    },
]


_RUN = {"type": "string", "description": "Project id: the folder name inside the runs directory (see list_projects)."}
TOOLS += [
    {"name": "list_projects",
     "description": "List every project in the runs folder with its status, next step and number of open user notes.",
     "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
    {"name": "get_project",
     "description": "Everything about one project in a single call: brief (scenario, device, app, data policy), run.json status and next step, artifacts, videos, variants, recent activity and the user's open notes and decisions. Start here when you are handed a project.",
     "inputSchema": {"type": "object", "properties": {"run": _RUN}, "required": ["run"], "additionalProperties": False}},
    {"name": "project_log",
     "description": "Write a short event into the project's activity feed that the person sees in the gallery (what you are doing, a question, a blocker, a result). It does not change run.json or approvals; use scripts/showtime_run.py note for status.",
     "inputSchema": {"type": "object", "properties": {
         "run": _RUN,
         "message": {"type": "string", "description": "One or two sentences, up to 500 characters."},
         "kind": {"type": "string", "enum": ["info", "progress", "question", "blocked", "done", "error"], "default": "info"}},
         "required": ["run", "message"], "additionalProperties": False}},
    {"name": "resolve_feedback",
     "description": "Mark one of the user's notes as handled after you acted on it.",
     "inputSchema": {"type": "object", "properties": {
         "run": _RUN, "id": {"type": "string", "description": "Note id from get_project."},
         "note": {"type": "string", "description": "What you did, up to 500 characters."}},
         "required": ["run", "id"], "additionalProperties": False}},
    {"name": "record_decision",
     "description": "Save a decision the user made in chat so the next agent does not ask again: which account may be on screen, acceptance of a rendered file, or a lasting preference for this project. Quote the user's own words. It is not an approval and does not replace review_gate.py.",
     "inputSchema": {"type": "object", "properties": {
         "run": _RUN,
         "topic": {"type": "string", "enum": ["data_policy", "acceptance", "preference"]},
         "summary": {"type": "string", "description": "The decision in one sentence, up to 300 characters."},
         "quote": {"type": "string", "description": "The user's words, verbatim, up to 500 characters."},
         "value": {"type": "string", "enum": ["demo", "current"], "description": "data_policy only."},
         "file": {"type": "string", "description": "acceptance only: the accepted file, relative to the project."}},
         "required": ["run", "topic", "summary", "quote"], "additionalProperties": False}},
]


_render = next(t for t in TOOLS if t["name"] == "render_variant")["inputSchema"]["properties"]
TOOLS.append({
    "name": "export_png",
    "description": "Export one full-resolution PNG frame of showtime.mp4. Defaults to transparent RGBA.",
    "inputSchema": {"type": "object", "properties": {
        "run": _render["run"], "zoom": _render["zoom"],
        "time": {"type": "number", "minimum": 0, "maximum": 86400, "description": "Frame time in seconds."},
        "background": {"type": "string", "default": "transparent",
                       "pattern": r"^(?:transparent|" + _render["background"]["pattern"][1:-1] + ")$",
                       "description": "Use transparent or a render_variant background."}},
        "required": ["run", "time"], "additionalProperties": False}
})


def validate(value, schema: dict, field: str = "arguments") -> None:
    """Check the subset of JSON Schema used by the tool definitions."""
    expected = schema["type"]
    types = expected if isinstance(expected, list) else [expected]
    kind = {dict: "object", str: "string", bool: "boolean", type(None): "null",
            float: "number", int: "number"}.get(type(value))
    if kind not in types:
        raise ValueError(f"{field}: expected {' or '.join(types)}")
    if kind == "object":
        if len(value) < schema.get("minProperties", 0):
            raise ValueError(f"{field}: specify at least one of {', '.join(schema['properties'])}")
        for key in schema.get("required", []):
            if key not in value:
                raise ValueError(f"{field}.{key} is required")
        for key, item in value.items():
            if key not in schema["properties"]:
                raise ValueError(f"{field}.{key} is not supported")
            validate(item, schema["properties"][key], f"{field}.{key}")
    elif kind == "string" and not value.strip():
        raise ValueError(f"{field} must not be blank")
    elif kind == "number":
        low, high = schema["minimum"], schema["maximum"]
        if not low <= value <= high:
            raise ValueError(f"{field} must be between {low} and {high}")
    if "pattern" in schema and not re.fullmatch(schema["pattern"], value):
        raise ValueError(f"{field}: {schema['description']}")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError(f"{field} must be one of {schema['enum']}")


def add_preview(result: dict, project: str | None = None) -> dict:
    # A gallery startup failure should never hide an already completed render.
    try:
        from server import ensure_server
        url = ensure_server()
    except Exception as exc:
        result.update(preview_url=None, preview_error=str(exc))
    else:
        result["preview_url"] = url
        if project:
            result["gallery_url"] = url + "?project=" + quote(project, safe="")
        if "file" in result:
            result["gallery_url"] = url + "?video=" + quote(result["file"], safe="")
            result["preview_media"] = url + "media?" + urlencode({"p": result["file"]})
    return result


def call_tool(name: str, args: dict) -> dict:
    if name == "doctor":
        import doctor
        return doctor.check()

    if name in ("get_folders", "set_folders"):
        import folders
        if name == "get_folders":
            return folders.get_folders()
        if name == "set_folders":
            import capture
            if capture.status()["state"] in ("recording", "finishing"):
                raise ValueError("Do not change folders while a draft recording is in progress")
        for key, value in args.items():
            path = Path(value)
            if not path.is_absolute() or not path.is_dir():
                raise ValueError(f"{key} must be an absolute path to an existing directory")
        return folders.set_folders(**args)

    if name in ("list_projects", "get_project", "project_log", "resolve_feedback", "record_decision"):
        import workspace
        if name == "list_projects":
            return {"projects": workspace.list_projects()}
        if name == "get_project":
            return add_preview(workspace.state(args["run"]), project=args["run"])
        if name == "project_log":
            return workspace.log(args["run"], "agent", args["message"], args.get("kind", "info"))
        if name == "record_decision":
            return workspace.record_decision(args["run"], args["topic"], args["summary"], args["quote"],
                                             args.get("value"), args.get("file"))
        return workspace.resolve_feedback(args["run"], args["id"], "agent", args.get("note"))

    import studio_core as core
    if name == "list_works":
        runs = core.list_runs()
        run = Path(args["run"]).name if "run" in args else None
        if run:
            runs = [r for r in runs if run in r["run_id"]]
        return add_preview({"runs": runs, "exports": core.list_exports(run)})
    if name in ("render_variant", "export_png"):
        zoom = args.get("zoom")
        if zoom is True or zoom == {}:
            zoom = {"zoom": 1.42}
        elif zoom is False:
            zoom = None
        if name == "export_png":
            run = core.find_run(args["run"])
            master = (run / "showtime.mp4").resolve()
            if master.parent != run:
                raise ValueError("The master must be inside the project")
            frame = core.export_png(master, args["time"], zoom, args.get("background", "transparent"))
            output = core.exports_root() / run.name
            if output.is_symlink() or output.resolve() == run:
                raise ValueError("Invalid export folder")
            output.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=output, prefix="frame-", suffix=".png", delete=False) as f:
                f.write(frame)
            return {"file": f.name, "sha256": core.sha256_file(Path(f.name))}
        return add_preview(core.render_variant(
            args["run"], args.get("master"), args.get("name"), zoom,
            sound=args.get("sound", False), preset=args.get("preset", "soft"),
            volume=args.get("volume", 1.0), background=args.get("background"), audit=args.get("audit", True)))
    if name == "audit_video":
        p = Path(args["path"]).expanduser().resolve()
        if not p.is_file():
            raise FileNotFoundError(str(p))
        return core.audit_video(p)
    if name == "preview_url":
        from server import ensure_server
        url = ensure_server()
        if args.get("open"):
            import webbrowser
            webbrowser.open(url)
        return {"url": url, "running": True}
    raise ValueError(f"unknown tool: {name}")


def send(msg: dict) -> None:
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def error(mid, code: int, message: str) -> None:
    send({"jsonrpc": "2.0", "id": mid, "error": {"code": code, "message": message}})


def handle(msg) -> None:
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return error(None, -32600, "Invalid request")
    if "id" not in msg:
        return  # Notifications never trigger tools or receive responses.
    mid = msg["id"]
    if type(mid) not in (int, str):
        return error(None, -32600, "Invalid request id")
    method = msg["method"]
    params = msg.get("params", {})
    if not isinstance(params, dict):
        return error(mid, -32602, "Expected an object for params")
    if method == "initialize":
        proto = params.get("protocolVersion")
        version = proto if proto in SUPPORTED_PROTOCOLS else SUPPORTED_PROTOCOLS[0]
        send({"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "showtime-studio", "version": VERSION},
            "instructions": "Post-production for showtime runs: springy tap-zoom camera, synthesized UI sounds, delivery audit and a local preview gallery (preview_url). Use doctor to check prerequisites. Share gallery_url after rendering. When you are handed a project, call get_project first, work inside that project folder, report progress with project_log and close the user's notes with resolve_feedback, and save what the user decides in chat with record_decision. Studio never creates approvals.",
        }})
    elif method == "ping":
        send({"jsonrpc": "2.0", "id": mid, "result": {}})
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}})
    elif method == "tools/call":
        name = params.get("name")
        args = params.get("arguments", {})
        tool = next((t for t in TOOLS if t["name"] == name), None)
        if tool is None:
            return error(mid, -32602, f"Unknown tool: {name}")
        try:
            validate(args, tool["inputSchema"])
        except ValueError as exc:
            return error(mid, -32602, str(exc))
        try:
            result = call_tool(name, args)
            send({"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False, indent=2)}],
                "structuredContent": result,
                "isError": False}})
        except Exception as e:  # noqa: BLE001
            send({"jsonrpc": "2.0", "id": mid, "result": {
                "content": [{"type": "text", "text": f"{type(e).__name__}: {e}"}],
                "isError": True}})
    elif method == "resources/list":
        send({"jsonrpc": "2.0", "id": mid, "result": {"resources": []}})
    elif method == "prompts/list":
        send({"jsonrpc": "2.0", "id": mid, "result": {"prompts": []}})
    else:
        error(mid, -32601, f"Method not found: {method}")


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except (ValueError, RecursionError):
            error(None, -32700, "Parse error")
            continue
        try:
            handle(msg)
        except Exception:
            traceback.print_exc(file=sys.stderr)
            if isinstance(msg, dict) and "id" in msg:
                error(msg["id"], -32603, "Internal error")


if __name__ == "__main__":
    main()
