#!/usr/bin/env python3
"""showtime-studio MCP server (stdio, newline-delimited JSON-RPC).

Exposes showtime post-production to agents:
  list_works         runs, masters and rendered variants with metadata
  render_variant     springy tap-zoom camera and/or synthesized UI sound on a run's master
  audit_video        run showtime's render_quality.py delivery audit on any MP4
  preview_url        ensure the local preview gallery is running; return its URL

Run: python mcp_server.py   (needs numpy + pillow, see studio/requirements.txt)
"""
from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import studio_core as core
import server as ui

VERSION = "0.1.0"
SUPPORTED_PROTOCOLS = ["2025-06-18", "2025-03-26", "2024-11-05"]

TOOLS = [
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
            "name": {"type": "string", "description": "Variant name (file stem in studio/exports/<run>/)."},
            "zoom": {"type": ["object", "boolean", "null"], "description": "false/null = no camera move; true = defaults; object: {zoom:1.42, focus:'first-centered'|'centered'|'target', in_lead:0.54, hold:1.1, out:0.6}.", "properties": {
                "zoom": {"type": "number"}, "focus": {"type": "string", "enum": ["first-centered", "centered", "target"]},
                "in_lead": {"type": "number"}, "hold": {"type": "number"}, "out": {"type": "number"}}},
            "sound": {"type": "boolean", "description": "Add synthesized tap clicks and zoom whooshes (AAC stereo).", "default": False},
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


def call_tool(name: str, args: dict) -> dict:
    if name == "list_works":
        runs = core.list_runs()
        if args.get("run"):
            runs = [r for r in runs if args["run"] in r["run_id"]]
        return {"runs": runs, "exports": core.list_exports(args.get("run")), "preview_url": ui.ensure_server()}
    if name == "render_variant":
        zoom = args.get("zoom")
        if zoom is True:
            zoom = {}
        elif zoom in (False, None):
            zoom = None
        elif isinstance(zoom, dict) and not zoom:
            zoom = None
        res = core.render_variant(args["run"], args.get("master"), args.get("name"), zoom,
                                  bool(args.get("sound", False)), audit=bool(args.get("audit", True)))
        url = ui.ensure_server()
        res["preview_url"] = url
        res["preview_media"] = f"{url}media?p={res['file']}"
        return res
    if name == "audit_video":
        p = Path(args["path"]).expanduser().resolve()
        if not p.is_file():
            raise FileNotFoundError(str(p))
        return core.audit_video(p)
    if name == "preview_url":
        url = ui.ensure_server()
        if args.get("open"):
            import webbrowser
            webbrowser.open(url)
        return {"url": url, "running": True}
    raise ValueError(f"unknown tool: {name}")


def send(msg: dict) -> None:
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def handle(msg: dict) -> None:
    mid = msg.get("id")
    method = msg.get("method")
    if method == "initialize":
        proto = (msg.get("params") or {}).get("protocolVersion")
        version = proto if proto in SUPPORTED_PROTOCOLS else SUPPORTED_PROTOCOLS[-1]
        send({"jsonrpc": "2.0", "id": mid, "result": {
            "protocolVersion": version,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "showtime-studio", "version": VERSION},
            "instructions": "Post-production for showtime runs: springy tap-zoom camera, synthesized UI sounds, delivery audit and a local preview gallery (preview_url). Call preview_url first and share the link with the user.",
        }})
    elif method in ("notifications/initialized", "initialized", "notifications/cancelled"):
        return
    elif method == "ping":
        send({"jsonrpc": "2.0", "id": mid, "result": {}})
    elif method == "tools/list":
        send({"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}})
    elif method == "tools/call":
        params = msg.get("params") or {}
        name = params.get("name")
        args = params.get("arguments") or {}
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
    elif mid is not None:
        send({"jsonrpc": "2.0", "id": mid, "error": {"code": -32601, "message": f"Method not found: {method}"}})


def main():
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except Exception:
            continue
        try:
            handle(msg)
        except Exception:
            traceback.print_exc(file=sys.stderr)
            if msg.get("id") is not None:
                send({"jsonrpc": "2.0", "id": msg["id"], "error": {"code": -32603, "message": "internal error"}})


if __name__ == "__main__":
    main()
