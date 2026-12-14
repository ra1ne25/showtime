"""The shared project workspace: one folder that the person, Studio and an agent all read.

Studio keeps its own files under <project>/studio/ (activity.jsonl, feedback.json).
It never writes run.json (upstream owns that, see scripts/showtime_run.py) and never creates
approvals: a decision typed by the person is stored as a quotable note that an agent may cite
when it records the real approval with review_gate.py.

Decisions the person gave an agent in chat (studio/decisions.json) are kept the same way:
a verbatim quote with its topic, so the next agent does not ask again. They are not approvals.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
import tempfile
import uuid

import folders
import studio_core as core

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows is not supported by Studio
    fcntl = None

DIR = "studio"
STAGES = ("planning", "preparing", "ready-to-record", "recorded", "editing", "rendered", "delivered")
ACTORS = ("user", "studio", "agent")
LOG_KINDS = ("info", "progress", "question", "blocked", "done", "error")
FEEDBACK_KINDS = ("note", "decision")
DECISION_TOPICS = ("data_policy", "acceptance", "preference")
DECISION_LIMIT = 100
MAX_TEXT = 2000
LOG_LIMIT_BYTES = 512 * 1024
LOG_KEEP = 500
SEEN_VIDEO_SKIP = ("render-work", "event-edit", "stage", "rehearsal")


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _text(value, field="text", limit=MAX_TEXT) -> str:
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError(f"Укажите {field}")
    value = value.strip()
    if len(value) > limit:
        raise ValueError(f"{field}: не больше {limit} символов")
    return value


def project_dir(project_id) -> Path:
    """Resolve a project by its exact folder name inside the runs directory."""
    if (not isinstance(project_id, str) or not project_id or project_id.startswith(".")
            or Path(project_id).name != project_id or "\\" in project_id):
        raise ValueError("Некорректный идентификатор проекта")
    root = Path(folders.get_folders()["runs"]).resolve()
    candidates = [root] if (root / "run.json").is_file() and root.name == project_id else [root / project_id]
    path = candidates[0]
    if path.is_symlink() or not (path / "run.json").is_file():
        raise FileNotFoundError("Проект не найден")
    return path


@contextmanager
def _locked(path: Path):
    directory = path / DIR
    directory.mkdir(exist_ok=True)
    with open(directory / ".lock", "a") as handle:
        if fcntl:
            fcntl.flock(handle, fcntl.LOCK_EX)
        try:
            yield directory
        finally:
            if fcntl:
                fcntl.flock(handle, fcntl.LOCK_UN)


def _read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write_json(path: Path, value) -> None:
    with tempfile.NamedTemporaryFile("w", dir=path.parent, prefix=".tmp-", delete=False, encoding="utf-8") as out:
        json.dump(value, out, ensure_ascii=False, indent=2)
        out.write("\n")
    os.replace(out.name, path)


# ----------------------------------------------------------------------------- activity log
def log(project_id: str, actor: str, message: str, kind: str = "info") -> dict:
    if actor not in ACTORS:
        raise ValueError("actor must be user, studio or agent")
    if kind not in LOG_KINDS:
        raise ValueError("kind must be one of " + ", ".join(LOG_KINDS))
    entry = {"id": uuid.uuid4().hex[:12], "time": _now(), "actor": actor, "kind": kind,
             "message": _text(message, "сообщение", 500)}
    path = project_dir(project_id)
    with _locked(path) as directory:
        journal = directory / "activity.jsonl"
        with journal.open("a", encoding="utf-8") as out:
            out.write(json.dumps(entry, ensure_ascii=False) + "\n")
        if journal.stat().st_size > LOG_LIMIT_BYTES:
            lines = journal.read_text(encoding="utf-8").splitlines()[-LOG_KEEP:]
            with tempfile.NamedTemporaryFile("w", dir=directory, prefix=".tmp-", delete=False, encoding="utf-8") as out:
                out.write("\n".join(lines) + "\n")
            os.replace(out.name, journal)
    return entry


def activity(path: Path, limit: int = 40) -> list[dict]:
    try:
        lines = (path / DIR / "activity.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    result = []
    for line in lines[-limit:]:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and isinstance(item.get("message"), str):
            result.append(item)
    return result


# ----------------------------------------------------------------------------- feedback
def _feedback(path: Path) -> list[dict]:
    items = _read_json(path / DIR / "feedback.json", [])
    return [i for i in items if isinstance(i, dict) and isinstance(i.get("id"), str)] if isinstance(items, list) else []


def add_feedback(project_id: str, text: str, kind: str = "note", at=None, video=None) -> dict:
    """A note or decision typed by the person, optionally pinned to a time in a video."""
    if kind not in FEEDBACK_KINDS:
        raise ValueError("kind must be note or decision")
    text = _text(text)
    if at is not None and (type(at) not in (int, float) or not math.isfinite(at) or not 0 <= at <= 86400):
        raise ValueError("Время должно быть числом секунд")
    if video is not None and (not isinstance(video, str) or not video.strip() or len(video) > 300 or "\x00" in video):
        raise ValueError("Некорректное имя видео")
    item = {"id": uuid.uuid4().hex[:12], "time": _now(), "kind": kind, "text": text,
            "at": None if at is None else round(float(at), 2), "video": video, "status": "open"}
    path = project_dir(project_id)
    with _locked(path) as directory:
        items = _feedback(path)
        items.append(item)
        _write_json(directory / "feedback.json", items)
    label = "Решение" if kind == "decision" else "Замечание"
    log(project_id, "user", f"{label}: {text[:200]}", "question" if kind == "note" else "info")
    return item


def resolve_feedback(project_id: str, feedback_id: str, actor: str = "agent", note: str | None = None) -> dict:
    if actor not in ACTORS:
        raise ValueError("actor must be user, studio or agent")
    path = project_dir(project_id)
    with _locked(path) as directory:
        items = _feedback(path)
        item = next((i for i in items if i["id"] == feedback_id), None)
        if item is None:
            raise ValueError("Замечание не найдено")
        item.update(status="done", resolved_by=actor, resolved_time=_now())
        if note is not None:
            item["resolution"] = _text(note, "комментарий", 500)
        _write_json(directory / "feedback.json", items)
    log(project_id, actor, f"Закрыто замечание {feedback_id}", "progress")
    return item


# ----------------------------------------------------------------------------- decisions
def _decisions(path: Path) -> list[dict]:
    items = _read_json(path / DIR / "decisions.json", [])
    keys = ("id", "time", "topic", "summary", "quote")
    return [i for i in items if isinstance(i, dict) and all(isinstance(i.get(k), str) for k in keys)] \
        if isinstance(items, list) else []


def record_decision(project_id: str, topic: str, summary: str, quote: str, value=None, file=None) -> dict:
    """What the person decided, in their own words. A later data_policy or acceptance replaces the earlier one."""
    if topic not in DECISION_TOPICS:
        raise ValueError("topic must be one of " + ", ".join(DECISION_TOPICS))
    item = {"id": uuid.uuid4().hex[:12], "time": _now(), "topic": topic,
            "summary": _text(summary, "summary", 300), "quote": _text(quote, "quote", 500)}
    if (topic == "data_policy") != (value is not None) or value not in (None, "demo", "current"):
        raise ValueError("value is required for data_policy only: demo or current")
    if (topic == "acceptance") != (file is not None):
        raise ValueError("file is required for acceptance only")
    path = project_dir(project_id)
    if value:
        item["value"] = value
    if file is not None:
        target = (path / _text(file, "file", 300)).resolve()
        if path not in target.parents or not target.is_file():
            raise ValueError("file must be an existing file inside the project")
        digest = hashlib.sha256()
        with target.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
        item.update(file=str(target.relative_to(path)), sha256=digest.hexdigest())
    with _locked(path) as directory:
        items = _decisions(path)
        if topic != "preference":
            items = [i for i in items if i["topic"] != topic]
        items.append(item)
        _write_json(directory / "decisions.json", items[-DECISION_LIMIT:])
    log(project_id, "agent", f"Записано решение пользователя: {item['summary']}")
    return item


# ----------------------------------------------------------------------------- state
def _videos(path: Path) -> list[dict]:
    found = []
    for video in sorted(path.rglob("*.mp4")):
        relative = video.relative_to(path)
        if video.name.startswith(".") or any(part in SEEN_VIDEO_SKIP for part in relative.parts) \
                or any(part.startswith(".") for part in relative.parts):
            continue
        try:
            stat = video.stat()
        except OSError:
            continue
        found.append({"id": str(relative), "path": str(video), "size_mb": round(stat.st_size / 1048576, 2),
                      "modified": datetime.fromtimestamp(stat.st_mtime).astimezone().isoformat(timespec="seconds"),
                      "draft": video.name.startswith("draft-")})
    return found


def _blocked(entries: list[dict]):
    for item in reversed(entries):
        if item.get("kind") == "blocked":
            return item["message"]
        if item.get("kind") in ("progress", "done") and item.get("actor") != "user":
            return None
    return None


def state(project_id: str) -> dict:
    path = project_dir(project_id)
    run = _read_json(path / "run.json", {})
    brief = _read_json(path / "studio-brief.json", None)
    artifacts = run.get("artifacts") if isinstance(run.get("artifacts"), dict) else {}
    status = run.get("status")
    entries = activity(path)
    items = _feedback(path)
    return {
        "id": path.name, "path": str(path),
        "title": (brief or {}).get("title") or path.name,
        "brief": brief if isinstance(brief, dict) else None,
        "status": status, "stages": list(STAGES),
        "stage_index": STAGES.index(status) if status in STAGES else -1,
        "next_step": run.get("next_step"),
        "simulator": run.get("simulator"), "app_path": run.get("app_path"),
        "artifacts": {name: {"path": rel, "exists": (path / rel).is_file()}
                      for name, rel in artifacts.items() if isinstance(rel, str)},
        "videos": _videos(path),
        "variants": [v for v in core.list_exports(path.name) if v["run_id"] == path.name],
        "blocked": _blocked(entries),
        "activity": entries,
        "feedback": items,
        "decisions": _decisions(path),
        "open_feedback": sum(i.get("status") == "open" for i in items),
        "updated": datetime.fromtimestamp((path / "run.json").stat().st_mtime).astimezone().isoformat(timespec="seconds"),
    }


def list_projects() -> list[dict]:
    root = Path(folders.get_folders()["runs"]).resolve()
    if not root.is_dir():
        return []
    directories = [root] if (root / "run.json").is_file() else sorted(root.iterdir(), reverse=True)
    result = []
    for path in directories:
        if path.name.startswith(".") or path.is_symlink() or not (path / "run.json").is_file():
            continue
        run = _read_json(path / "run.json", {})
        brief = _read_json(path / "studio-brief.json", None)
        entries = activity(path, 1)
        items = _feedback(path)
        result.append({"id": path.name, "title": (brief or {}).get("title") or path.name,
                       "status": run.get("status"), "next_step": run.get("next_step"),
                       "studio": isinstance(brief, dict),
                       "open_feedback": sum(i.get("status") == "open" for i in items),
                       "last_activity": entries[-1]["time"] if entries else None,
                       "updated": datetime.fromtimestamp((path / "run.json").stat().st_mtime)
                       .astimezone().isoformat(timespec="seconds")})
    return result


# ----------------------------------------------------------------------------- hand-off prompt
_POLICY = {
    "demo": ("Данные в кадре: только демо-аккаунт без личных имён. Не используйте настоящий аккаунт.",
             "Data on screen: a demo account only, no personal names. Do not use the real account."),
    "current": ("Данные в кадре: текущий аккаунт как есть. Любое сохранение создаст настоящую запись.",
                "Data on screen: the current account as is. Any save creates a real record."),
    "ask": ("Данные в кадре: решение не принято. Прежде чем снимать, спросите, какой аккаунт использовать "
            "(демо или текущий), и не сохраняйте ничего в настоящих данных.",
            "Data on screen: not decided. Ask which account to use (demo or current) before recording, "
            "and save nothing to real data."),
}


MCP_NAME = "showtime-studio"


def mcp_info() -> dict:
    """How an agent session connects to Studio over MCP (stdio), with this machine's real paths."""
    venv = core.SHOWTIME / ".venv/bin/python"
    python = str(venv) if venv.exists() or venv.is_symlink() else "python3"
    script = str(core.STUDIO / "mcp_server.py")
    return {"name": MCP_NAME, "python": python, "script": script,
            "command": f"claude mcp add --scope user {MCP_NAME} -- {python} {script}"}


def mcp_preamble(lang: str = "ru") -> str:
    """Opening block of every prompt Studio hands to an agent: work through MCP or stop and say so."""
    info = mcp_info()
    if lang == "ru":
        return (
            f"Работайте со Studio только через MCP-сервер «{info['name']}». Перед началом убедитесь, что его инструменты "
            "(get_project, project_log, resolve_feedback, record_decision, list_works, render_variant) есть в вашей сессии. "
            "Если их нет, сервер не подключён: остановитесь, сразу скажите об этом пользователю и не ищите обходных путей "
            "(не подменяйте инструменты чтением и записью служебных файлов Studio: studio/*.json, activity.jsonl). "
            f"Пользователю нужно выполнить в терминале:\n{info['command']}\nи открыть новую сессию агента.")
    return (
        f"Work with Studio only through the MCP server “{info['name']}”. Before you start, make sure its tools "
        "(get_project, project_log, resolve_feedback, record_decision, list_works, render_variant) exist in your session. "
        "If they do not, the server is not connected: stop, tell the user right away and do not look for a workaround "
        "(do not replace the tools by reading or writing Studio's own files: studio/*.json, activity.jsonl). "
        f"The user needs to run in a terminal:\n{info['command']}\nand open a new agent session.")


def continue_prompt(project_id: str, lang: str = "ru") -> str:
    """A short prompt that points an agent at the project; the project itself carries the context."""
    if lang not in ("ru", "en"):
        raise ValueError("lang must be ru or en")
    s = state(project_id)
    ru = lang == "ru"
    brief = s["brief"] or {}
    decided = next((d.get("value") for d in s["decisions"] if d["topic"] == "data_policy"), None)
    policy = _POLICY.get(decided or brief.get("data_policy"), _POLICY["ask"])[0 if ru else 1]
    skill = str(core.SHOWTIME / "SKILL.md")
    open_items = [i for i in s["feedback"] if i.get("status") == "open"]
    def describe(item):
        label = {"decision": "решение" if ru else "decision", "note": "замечание" if ru else "note"}[item["kind"]]
        when = "" if item.get("at") is None else (" @%s с" if ru else " @%ss") % item["at"]
        return "- [%s] %s%s: %s" % (item["id"], label, when, item["text"])

    notes = "\n".join(describe(i) for i in open_items) or ("- нет" if ru else "- none")
    recent = "\n".join(f"- {e.get('time', '')[11:19]} {e.get('actor')}: {e['message']}" for e in s["activity"][-5:]) \
        or ("- пусто" if ru else "- empty")
    # Typed decisions stay listed after their note is closed; open ones are already above.
    typed = [("- %s" % i["text"]) for i in s["feedback"] if i.get("kind") == "decision" and i.get("status") != "open"]
    decisions = "\n".join(
        ["- %s («%s»)" % (d["summary"], d["quote"]) + (" · %s, sha256 %s" % (d["file"], d["sha256"][:12]) if "sha256" in d else "")
         for d in s["decisions"]] + typed) or ("- нет" if ru else "- none")
    blocked = (f"\nЗаблокировано: {s['blocked']}" if ru else f"\nBlocked: {s['blocked']}") if s["blocked"] else ""
    if ru:
        return (
            f"Продолжите видео-проект «{s['title']}».\n\n{mcp_preamble('ru')}\n\n"
            f"Проект (аргумент run для MCP): {s['id']}\nПапка проекта: {s['path']}\nИнструкция showtime: {skill}\n\n"
            f"Статус: {s['status']} · следующий шаг: {s['next_step']}{blocked}\n"
            f"{policy}\n\nУже решено пользователем (не переспрашивайте; это не согласования):\n{decisions}\n\n"
            f"Открытые замечания пользователя:\n{notes}\n\nПоследние события:\n{recent}\n\n"
            "Как работать:\n"
            f"1. Вызовите MCP-инструмент get_project с аргументом {{\"run\": \"{s['id']}\"}} и работайте внутри папки проекта. Без ответа этого инструмента не продолжайте.\n"
            "2. Статус двигайте через scripts/showtime_run.py note, короткие события пишите через project_log, решения пользователя из чата сохраняйте через record_decision, закрывайте замечания через resolve_feedback.\n"
            "3. Studio сам согласований не создаёт. Решение пользователя из замечаний можно процитировать дословно как источник "
            "(source: «Showtime Studio project», reference: id замечания), но запишите его через review_gate.py "
            "и только для показанной версии сценария (manifest_sha256). Нет решения для этой версии — спросите пользователя.\n"
            "4. Не придумывайте данные в кадре и не подтверждайте то, чего пользователь не писал.")
    return (
        f"Continue the video project “{s['title']}”.\n\n{mcp_preamble('en')}\n\n"
        f"Project (the run argument for MCP): {s['id']}\nProject folder: {s['path']}\nShowtime instructions: {skill}\n\n"
        f"Status: {s['status']} · next step: {s['next_step']}{blocked}\n"
        f"{policy}\n\nAlready decided by the user (do not ask again; these are not approvals):\n{decisions}\n\n"
        f"Open notes from the user:\n{notes}\n\nRecent events:\n{recent}\n\n"
        "How to work:\n"
        f"1. Call the MCP tool get_project with {{\"run\": \"{s['id']}\"}} and work inside the project folder. Do not continue without an answer from this tool.\n"
        "2. Move the status with scripts/showtime_run.py note, write short events with project_log, save what the user decides in chat with record_decision, close notes with resolve_feedback.\n"
        "3. Studio never creates approvals. A decision the user typed in a note may be cited verbatim as provenance "
        "(source: “Showtime Studio project”, reference: the note id), but record it with review_gate.py and only for "
        "the scenario version that was shown (manifest_sha256). If there is no decision for this version, ask the user.\n"
        "4. Do not invent on-screen data and do not confirm what the user did not write.")


# ----------------------------------------------------------------------------- HTTP dispatch
def dispatch(action: str, data: dict):
    """Browser actions. Everything that arrives over HTTP is the person acting."""
    if not isinstance(data, dict):
        raise ValueError("Ожидается объект")
    if action == "list":
        return list_projects()
    if action == "mcp":
        return mcp_info()
    project = data.get("id")
    if action == "get":
        return state(project)
    if action == "prompt":
        return {"prompt": continue_prompt(project, data.get("lang", "ru"))}
    if action == "log":
        return log(project, "user", data.get("message"), "info")
    if action == "feedback":
        return add_feedback(project, data.get("text"), data.get("kind", "note"), data.get("at"), data.get("video"))
    if action == "resolve":
        return resolve_feedback(project, data.get("feedback"), "user", data.get("note"))
    raise ValueError("Неизвестное действие")


ACTIONS = ("list", "get", "prompt", "log", "feedback", "resolve", "mcp")
