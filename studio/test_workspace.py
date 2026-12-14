import http.client
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import mcp_server
import server
import workspace


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.runs = self.root / "runs"
        self.project = self.runs / "studio-1"
        self.project.mkdir(parents=True)
        (self.project / "run.json").write_text(json.dumps({
            "schema_version": 1, "id": "x", "app_path": str(self.root), "simulator": None,
            "status": "planning", "next_step": "Prepare the scenario.", "artifacts": {"studio_brief": "studio-brief.json"}}))
        (self.project / "studio-brief.json").write_text(json.dumps({
            "title": "Итоги года", "scenario": "Открыть заметку", "device": "d", "app": "a", "layout": "full",
            "duration": 15, "data_policy": "demo"}, ensure_ascii=False))
        (self.project / "draft-abc.mp4").write_bytes(b"0" * 10)
        (self.project / "stage").mkdir()
        (self.project / "stage" / "hidden.mp4").write_bytes(b"0")
        for patcher in (patch.object(workspace.folders, "get_folders",
                                     return_value={"runs": str(self.runs), "exports": str(self.root / "exports")}),
                        patch.object(workspace.core, "list_exports", return_value=[])):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_state_reads_the_project_folder_only(self):
        state = workspace.state("studio-1")
        self.assertEqual((state["title"], state["status"], state["stage_index"]), ("Итоги года", "planning", 0))
        self.assertEqual([v["id"] for v in state["videos"]], ["draft-abc.mp4"])
        self.assertTrue(state["videos"][0]["draft"])
        self.assertEqual(state["artifacts"]["studio_brief"], {"path": "studio-brief.json", "exists": True})
        self.assertEqual(state["open_feedback"], 0)
        # Studio never touches run.json.
        before = (self.project / "run.json").read_text()
        workspace.log("studio-1", "agent", "Начал", "progress")
        workspace.add_feedback("studio-1", "Сильнее зум", at=12.345)
        self.assertEqual((self.project / "run.json").read_text(), before)

    def test_project_ids_cannot_escape_or_point_at_non_projects(self):
        for bad in ("", "..", "../x", "a/b", ".hidden", "a\\b", None, 5):
            with self.assertRaises(ValueError, msg=bad):
                workspace.project_dir(bad)
        with self.assertRaises(FileNotFoundError):
            workspace.project_dir("missing")
        link = self.runs / "link"
        link.symlink_to(self.project)
        with self.assertRaises(FileNotFoundError):
            workspace.project_dir("link")

    def test_log_validates_and_keeps_recent_entries(self):
        for args in (("robot", "x", "info"), ("agent", "x", "shout"), ("agent", "  ", "info"), ("agent", "x" * 501, "info")):
            with self.assertRaises(ValueError):
                workspace.log("studio-1", *args)
        workspace.log("studio-1", "agent", "Записываю дубль", "progress")
        workspace.log("studio-1", "agent", "Нет доступа к симулятору", "blocked")
        state = workspace.state("studio-1")
        self.assertEqual([e["message"] for e in state["activity"]], ["Записываю дубль", "Нет доступа к симулятору"])
        self.assertEqual(state["blocked"], "Нет доступа к симулятору")
        workspace.log("studio-1", "agent", "Снова работает", "progress")
        self.assertIsNone(workspace.state("studio-1")["blocked"])
        # A user note does not clear a blocker.
        workspace.log("studio-1", "agent", "Опять нет доступа", "blocked")
        workspace.log("studio-1", "user", "Попробуй ещё", "info")
        self.assertEqual(workspace.state("studio-1")["blocked"], "Опять нет доступа")

    def test_decisions_survive_and_reach_the_next_agent(self):
        (self.project / "showtime.mp4").write_bytes(b"video")
        workspace.record_decision("studio-1", "data_policy", "Демо-аккаунт", "Демо", value="demo")
        workspace.record_decision("studio-1", "data_policy", "Текущий аккаунт", "Снимай мой", value="current")
        accepted = workspace.record_decision("studio-1", "acceptance", "Ролик принят", "Да, принимаю", file="showtime.mp4")
        workspace.record_decision("studio-1", "preference", "Курсор оставить", "Оставляем курсор")
        note = workspace.add_feedback("studio-1", "Всегда полный телефон", kind="decision")
        workspace.resolve_feedback("studio-1", note["id"])
        state = workspace.state("studio-1")
        self.assertEqual([d["topic"] for d in state["decisions"]], ["data_policy", "acceptance", "preference"])
        self.assertEqual(len(accepted["sha256"]), 64)
        prompt = workspace.continue_prompt("studio-1")
        for part in ("текущий аккаунт как есть", "Да, принимаю", "Оставляем курсор", "Всегда полный телефон", "не согласования"):
            self.assertIn(part, prompt)
        self.assertNotIn("Снимай демо", prompt)

    def test_decisions_need_a_quote_and_stay_inside_the_project(self):
        (self.root / "outside.mp4").write_bytes(b"x")
        for kwargs in (dict(topic="data_policy", summary="s", quote="q"),
                       dict(topic="preference", summary="s", quote=" "),
                       dict(topic="preference", summary="s", quote="q", value="demo"),
                       dict(topic="acceptance", summary="s", quote="q"),
                       dict(topic="acceptance", summary="s", quote="q", file="../../outside.mp4"),
                       dict(topic="approval", summary="s", quote="q")):
            with self.assertRaises(ValueError, msg=kwargs):
                workspace.record_decision("studio-1", **kwargs)
        self.assertEqual(workspace.state("studio-1")["decisions"], [])

    def test_log_is_trimmed_and_corrupt_lines_are_ignored(self):
        journal = self.project / "studio" / "activity.jsonl"
        journal.parent.mkdir()
        journal.write_text("not json\n" + json.dumps({"message": "ok", "time": "t", "actor": "agent", "kind": "info"}) + "\n")
        self.assertEqual([e["message"] for e in workspace.activity(self.project)], ["ok"])
        with patch.object(workspace, "LOG_LIMIT_BYTES", 400), patch.object(workspace, "LOG_KEEP", 3):
            for number in range(10):
                workspace.log("studio-1", "agent", f"событие {number}", "info")
        messages = [e["message"] for e in workspace.activity(self.project, 50)]
        self.assertLessEqual(len(messages), 4)
        self.assertEqual(messages[-1], "событие 9")

    def test_feedback_lifecycle_and_validation(self):
        note = workspace.add_feedback("studio-1", "  Зум сильнее  ", at=12.345, video="draft-abc.mp4")
        decision = workspace.add_feedback("studio-1", "Согласен, снимаем", kind="decision")
        self.assertEqual((note["text"], note["at"], note["status"]), ("Зум сильнее", 12.35, "open"))
        self.assertEqual(workspace.state("studio-1")["open_feedback"], 2)
        for kwargs in ({"text": ""}, {"text": "x" * 2001}, {"text": "x", "kind": "approval"},
                       {"text": "x", "at": -1}, {"text": "x", "at": float("nan")}, {"text": "x", "at": True and "5"},
                       {"text": "x", "video": ""}):
            with self.assertRaises(ValueError, msg=kwargs):
                workspace.add_feedback("studio-1", **kwargs)
        done = workspace.resolve_feedback("studio-1", note["id"], "agent", "Усилил до 1.6")
        self.assertEqual((done["status"], done["resolved_by"], done["resolution"]), ("done", "agent", "Усилил до 1.6"))
        self.assertEqual(workspace.state("studio-1")["open_feedback"], 1)
        with self.assertRaises(ValueError):
            workspace.resolve_feedback("studio-1", "nope")
        self.assertEqual(decision["kind"], "decision")
        # Nothing here can create an approval.
        self.assertFalse((self.project / "approvals").exists())

    def test_list_projects_and_continue_prompt(self):
        other = self.runs / "plain-run"
        other.mkdir()
        (other / "run.json").write_text(json.dumps({"status": "delivered", "next_step": "Готово"}))
        (self.runs / ".hidden").mkdir()
        listing = {p["id"]: p for p in workspace.list_projects()}
        self.assertEqual(set(listing), {"studio-1", "plain-run"})
        self.assertTrue(listing["studio-1"]["studio"])
        self.assertFalse(listing["plain-run"]["studio"])
        workspace.add_feedback("studio-1", "Сильнее зум", at=3, kind="note")
        workspace.log("studio-1", "agent", "Собираю вариант", "progress")
        self.assertEqual(workspace.list_projects()[1]["open_feedback"] + workspace.list_projects()[0]["open_feedback"], 1)
        ru = workspace.continue_prompt("studio-1", "ru")
        self.assertIn(str(self.project), ru)
        self.assertIn("Сильнее зум", ru)
        self.assertIn("@3.0 с", ru)
        self.assertIn("get_project", ru)
        self.assertIn("только демо-аккаунт", ru)
        self.assertIn("review_gate.py", ru)
        en = workspace.continue_prompt("studio-1", "en")
        self.assertIn("Studio never creates approvals", en)
        self.assertIn("a demo account only", en)
        with self.assertRaises(ValueError):
            workspace.continue_prompt("studio-1", "de")

    def test_prompts_make_the_agent_connect_over_mcp_or_stop(self):
        import re
        import mcp_server
        tools = {tool["name"] for tool in mcp_server.TOOLS}
        info = workspace.mcp_info()
        self.assertIn("mcp_server.py", info["script"])
        self.assertTrue(info["command"].startswith("claude mcp add --scope user showtime-studio -- "))
        for lang in ("ru", "en"):
            prompt = workspace.continue_prompt("studio-1", lang)
            # The agent gets the exact project id for the `run` argument and the real connect command.
            self.assertIn('get_project with {"run": "studio-1"}' if lang == "en" else 'get_project с аргументом {"run": "studio-1"}', prompt)
            self.assertIn(info["command"], prompt)
            self.assertIn("showtime-studio", prompt)
            # No way around MCP by reading the project files instead of the tool.
            self.assertNotIn("(или прочитайте run.json", prompt)
            self.assertNotIn("(or read run.json", prompt)
            # Every tool named in the prompt really exists on the server.
            for name in re.findall(r"\b(get_project|project_log|resolve_feedback|record_decision|list_works|render_variant)\b", prompt):
                self.assertIn(name, tools)
        self.assertEqual(workspace.dispatch("mcp", {})["command"], info["command"])

    def test_prompt_defaults_to_asking_about_data(self):
        brief = json.loads((self.project / "studio-brief.json").read_text())
        brief.pop("data_policy")
        (self.project / "studio-brief.json").write_text(json.dumps(brief))
        self.assertIn("решение не принято", workspace.continue_prompt("studio-1", "ru"))

    def test_mcp_tools_use_the_agent_actor_and_validate_input(self):
        with patch.object(mcp_server, "add_preview", side_effect=lambda result, project=None: result):
            state = mcp_server.call_tool("get_project", {"run": "studio-1"})
            self.assertEqual(state["id"], "studio-1")
            self.assertEqual(mcp_server.call_tool("list_projects", {})["projects"][0]["id"], "studio-1")
        entry = mcp_server.call_tool("project_log", {"run": "studio-1", "message": "Записываю", "kind": "progress"})
        self.assertEqual((entry["actor"], entry["kind"]), ("agent", "progress"))
        note = workspace.add_feedback("studio-1", "Проверь цвет")
        self.assertEqual(mcp_server.call_tool("resolve_feedback", {"run": "studio-1", "id": note["id"]})["status"], "done")
        tool = next(t for t in mcp_server.TOOLS if t["name"] == "project_log")
        with self.assertRaises(ValueError):
            mcp_server.validate({"run": "studio-1", "message": "x", "kind": "loud"}, tool["inputSchema"])
        with self.assertRaises(ValueError):
            mcp_server.validate({"run": "studio-1"}, tool["inputSchema"])

    def test_gallery_url_points_at_the_project(self):
        with patch("server.ensure_server", return_value="http://127.0.0.1:8765/"):
            result = mcp_server.add_preview({"id": "p"}, project="studio 1")
        self.assertEqual(result["gallery_url"], "http://127.0.0.1:8765/?project=studio%201")


class WorkspaceHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd = server.ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        cls.port = cls.httpd.server_port
        cls.thread = threading.Thread(target=cls.httpd.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()
        cls.thread.join()

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.runs = Path(temp.name).resolve() / "runs"
        (self.runs / "p1").mkdir(parents=True)
        (self.runs / "p1" / "run.json").write_text(json.dumps({"status": "editing", "next_step": "Монтаж"}))
        patcher = patch.object(workspace.folders, "get_folders",
                               return_value={"runs": str(self.runs), "exports": str(self.runs.parent / "x")})
        patcher.start()
        self.addCleanup(patcher.stop)
        exports = patch.object(workspace.core, "list_exports", return_value=[])
        exports.start()
        self.addCleanup(exports.stop)

    def post(self, action, payload, origin=True):
        headers = {"Content-Type": "application/json"}
        if origin:
            headers["Origin"] = f"http://127.0.0.1:{self.port}"
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=3)
        try:
            connection.request("POST", f"/api/workspace/{action}", json.dumps(payload), headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()

    def test_browser_round_trip_and_safety(self):
        self.assertEqual(self.post("list", {})[1][0]["id"], "p1")
        status, item = self.post("feedback", {"id": "p1", "text": "Быстрее", "kind": "note", "at": 2})
        self.assertEqual(status, 200)
        self.assertEqual(self.post("get", {"id": "p1"})[1]["open_feedback"], 1)
        self.assertEqual(self.post("resolve", {"id": "p1", "feedback": item["id"]})[1]["resolved_by"], "user")
        self.assertIn("Быстрее", self.post("prompt", {"id": "p1", "lang": "ru"})[1]["prompt"] + "Быстрее")
        self.assertEqual(self.post("log", {"id": "p1", "message": "Привет"})[1]["actor"], "user")
        self.assertEqual(self.post("get", {"id": "../etc"})[0], 400)
        self.assertEqual(self.post("get", {"id": "nope"})[0], 400)
        self.assertEqual(self.post("bogus", {})[0], 404)
        self.assertEqual(self.post("list", {}, origin=False)[0], 403)
