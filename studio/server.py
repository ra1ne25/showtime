#!/usr/bin/env python3
"""Tiny local web UI for previewing showtime studio variants.

Usage: server.py [--port 8765] [--open]
Serves the gallery page, a JSON API and range-capable media streaming.
"""
from __future__ import annotations

import argparse
import json
import mimetypes
import os
import socket
import subprocess
import sys
import time
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import studio_core as core

PORT = int(os.environ.get("SHOWTIME_STUDIO_PORT", "8765"))

PAGE = """<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>showtime studio</title>
<style>
:root{color-scheme:dark}
*{box-sizing:border-box}
body{margin:0;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,sans-serif;background:#0e1116;color:#e6edf3}
header{padding:20px 28px 8px;display:flex;align-items:baseline;gap:12px;flex-wrap:wrap}
header h1{margin:0;font-size:22px;letter-spacing:-.02em}
header .sub{color:#8b949e;font-size:13px}
main{padding:8px 28px 48px;max-width:1500px;margin:0 auto}
h2{font-size:15px;color:#8b949e;font-weight:600;text-transform:uppercase;letter-spacing:.06em;margin:26px 0 12px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:18px}
.card{background:#161b22;border:1px solid #262c36;border-radius:14px;overflow:hidden;display:flex;flex-direction:column}
.card video{width:100%;aspect-ratio:1/1;background:#000;display:block}
.meta{padding:12px 14px 14px;display:flex;flex-direction:column;gap:8px}
.name{font-weight:600;font-size:14px;word-break:break-all}
.run{color:#8b949e;font-size:12px}
.chips{display:flex;flex-wrap:wrap;gap:6px}
.chip{font-size:11px;padding:2px 8px;border-radius:999px;background:#21262d;color:#c9d1d9;border:1px solid #30363d}
.chip.ok{background:#12361f;color:#7ee2a8;border-color:#1f6f3f}
.chip.warn{background:#3b1f1f;color:#ffb3b3;border-color:#7a2e2e}
.chip.acc{background:#1a2740;color:#9cc3ff;border-color:#2c4a7c}
.path{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:11px;color:#6e7681;word-break:break-all}
.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
a.btn,button.btn{font-size:12px;color:#c9d1d9;background:#21262d;border:1px solid #30363d;border-radius:8px;padding:4px 10px;text-decoration:none;cursor:pointer}
a.btn:hover,button.btn:hover{background:#30363d}
.empty{color:#8b949e;padding:20px 0}
footer{color:#6e7681;font-size:12px;padding:0 28px 24px;max-width:1500px;margin:0 auto}
code{background:#21262d;padding:1px 5px;border-radius:5px;font-size:12px}
</style></head><body>
<header><h1>showtime studio</h1><span class="sub">preview gallery · local</span><span id="updated" class="sub"></span></header>
<main id="app">loading…</main>
<footer>Built on <a style="color:#58a6ff" href="https://github.com/mishanaer/showtime">mishanaer/showtime</a> · variants live in <code>studio/exports/</code> · refresh to see new renders</footer>
<script>
function chip(t, cls){ return `<span class="chip ${cls||''}">${t}</span>`; }
function card(v){
  const c=[];
  c.push(chip(v.resolution||''));
  c.push(chip(v.duration+'s'));
  c.push(v.audio ? chip('sound: '+v.audio,'acc') : chip('silent'));
  if(v.audit_passed===true) c.push(chip('audit ✓','ok'));
  if(v.audit_passed===false) c.push(chip('audit ✗','warn'));
  if(v.recipe) c.push(chip(v.recipe,'acc'));
  return `<div class="card">
    <video controls loop playsinline preload="metadata" src="/media?p=${encodeURIComponent(v.path)}"></video>
    <div class="meta">
      <div class="name">${v.name}</div>
      ${v.run_id?`<div class="run">run: ${v.run_id}</div>`:''}
      <div class="chips">${c.join('')}</div>
      <div class="path">${v.path}</div>
      <div class="row"><a class="btn" href="/media?p=${encodeURIComponent(v.path)}" target="_blank">open</a>
      ${v.sha256?`<span class="run" title="${v.sha256}">sha ${v.sha256.slice(0,10)}…</span>`:''}
      ${v.size_mb?`<span class="run">${v.size_mb} MB</span>`:''}</div>
    </div></div>`;
}
async function load(){
  const r=await fetch('/api/works'); const d=await r.json();
  const app=document.getElementById('app');
  let html='';
  if(d.exports && d.exports.length){
    html+='<h2>Variants · studio/exports</h2><div class="grid">';
    for(const e of d.exports){
      let recipe=[];
      if(e.zoom){ recipe.push('zoom '+(e.zoom.zoom||1.42)+'×'+(e.zoom.focus?', '+e.zoom.focus:'')); }
      if(e.sound) recipe.push('sound');
      html+=card({name:e.name+'.mp4',run_id:e.run_id,path:e.file,resolution:(e.info?e.info.width+'x'+e.info.height:''),
        duration:e.duration?Number(e.duration).toFixed(2):'', audio:e.info?e.info.audio:null,audit_passed:e.audit_passed,sha256:e.sha256,recipe:recipe.join(' + ')||'master'});
    }
    html+='</div>';
  }
  for(const run of d.runs){
    html+=`<h2>Run · ${run.run_id} <span style="text-transform:none;letter-spacing:0">· ${run.status||''}</span></h2>`;
    html+=`<div class="sub" style="color:#8b949e;font-size:12px;margin:-4px 0 10px">${(run.story||'').slice(0,220)}</div>`;
    html+='<div class="grid">'+run.videos.map(v=>card({name:v.id.split('/').pop(),run_id:'',path:v.path,resolution:v.resolution,duration:v.duration,audio:v.audio,sha256:v.sha256,size_mb:v.size_mb})).join('')+'</div>';
  }
  if(!html) html='<div class="empty">No runs or variants yet. Ask the agent to call <code>render_variant</code> in the showtime-studio MCP.</div>';
  app.innerHTML=html;
  document.getElementById('updated').textContent='· updated '+new Date().toLocaleTimeString();
}
load(); setInterval(load, 4000);
</script></body></html>
"""


class Handler(BaseHTTPRequestHandler):
    server_version = "showtime-studio/0.1"

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body=b"", ctype="text/plain; charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.end_headers()

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)
        if path in ("/", "/index.html"):
            self._send(200, PAGE.encode(), "text/html; charset=utf-8")
        elif path == "/api/works":
            works = {"runs": core.list_runs(), "exports": core.list_exports()}
            self._send(200, json.dumps(works, ensure_ascii=False).encode(), "application/json")
        elif path == "/api/health":
            self._send(200, json.dumps({"ok": True, "studio": str(core.STUDIO)}).encode(), "application/json")
        elif path == "/media":
            p = (qs.get("p") or [""])[0]
            try:
                file_path = Path(urllib.parse.unquote(p)).resolve()
            except Exception:
                return self._send(400, b"bad path")
            if not file_path.is_file() or file_path.suffix.lower() not in (".mp4", ".png", ".jpg", ".jpeg", ".gif"):
                return self._send(404, b"not found")
            self._stream_file(file_path)
        else:
            self._send(404, b"not found")

    def _stream_file(self, file_path: Path):
        size = file_path.stat().st_size
        ctype = mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes="):
            try:
                spec = rng[6:].split(",")[0].strip()
                start_s, end_s = spec.split("-")
                if start_s == "":
                    length = int(end_s)
                    start = max(0, size - length)
                    end = size - 1
                else:
                    start = int(start_s)
                    end = int(end_s) if end_s else size - 1
                start = max(0, start)
                end = min(end, size - 1)
                if start > end:
                    raise ValueError
            except Exception:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            length = end - start + 1
            self.send_response(206)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            if self.command == "HEAD":
                return
            with open(file_path, "rb") as f:
                f.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = f.read(min(1 << 20, remaining))
                    if not chunk:
                        break
                    try:
                        self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError):
                        return
                    remaining -= len(chunk)
        else:
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(size))
            self.end_headers()
            if self.command == "HEAD":
                return
            with open(file_path, "rb") as f:
                while True:
                    chunk = f.read(1 << 20)
                    if not chunk:
                        break
                    try:
                        self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError):
                        return


def port_open(port: int = PORT) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.25)
        return s.connect_ex(("127.0.0.1", port)) == 0


def ensure_server(port: int = PORT) -> str:
    """Start the preview server detached if it is not already listening; return its URL."""
    if not port_open(port):
        log = core.STUDIO / "server.log"
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--port", str(port)],
                         stdout=open(log, "ab"), stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                         start_new_session=True, cwd=str(core.STUDIO))
        for _ in range(60):
            if port_open(port):
                break
            time.sleep(0.1)
    return f"http://127.0.0.1:{port}/"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=PORT)
    ap.add_argument("--open", action="store_true")
    a = ap.parse_args()
    httpd = ThreadingHTTPServer(("127.0.0.1", a.port), Handler)
    url = f"http://127.0.0.1:{a.port}/"
    print(f"showtime studio UI: {url}", flush=True)
    if a.open:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
