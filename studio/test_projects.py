import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import projects


UPSTREAM = (projects.SHOWTIME / ".venv/bin/python").is_file() and (projects.SHOWTIME / "scripts/showtime_run.py").is_file()


@unittest.skipUnless(UPSTREAM, "needs the upstream showtime checkout and its .venv (docs/install.md)")
class ProjectTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name).resolve()
        self.runs = root / "new runs"
        self.app = root / "Example.app"
        self.app.mkdir()
        self.device = {"id": "device-1", "name": "iPhone 18 Pro", "runtime": "iOS 27", "state": "Booted"}
        self.installed = {"id": "example.app", "name": "Example", "path": str(self.app)}
        self.data = {"title": "Новый ролик", "scenario": "Open a note.\nShow a result.", "device": "device-1",
                     "app": "example.app", "layout": "full", "duration": 15}
        for mock in (
            patch.object(projects.folders, "get_folders", return_value={"runs": str(self.runs)}),
            patch.object(projects.simulators, "devices", return_value=[self.device]),
            patch.object(projects.simulators, "apps", return_value=[self.installed]),
        ):
            mock.start()
            self.addCleanup(mock.stop)

    def test_create_uses_real_upstream_planning_and_never_overwrites(self):
        first = projects.create(self.data)
        second = projects.create(self.data)
        self.assertNotEqual(first["id"], second["id"])
        self.assertCountEqual(projects.list_projects(), [first, second])
        self.assertEqual(projects.get(first["id"]), first)
        directory = self.runs / first["id"]
        manifest = json.loads((directory / "run.json").read_text())
        self.assertEqual(manifest["status"], "planning")
        self.assertEqual(manifest["simulator"], self.device["id"])
        self.assertEqual(manifest["app_path"], str(self.app))
        self.assertEqual(manifest["artifacts"], {"studio_brief": "studio-brief.json"})
        self.assertFalse((directory / "approvals").exists())
        self.assertFalse((directory / "scenario.json").exists())
        self.assertTrue(Path(first["brief"]["skill_path"]).is_file())
        self.assertEqual(first["brief"]["device_name"], self.device["name"])
        self.assertEqual(first["brief"]["app_name"], self.installed["name"])
        self.assertEqual(first["brief"]["scenario"], self.data["scenario"])

    def test_project_directory_overrides_container(self):
        source = self.app.parent / "app source"
        source.mkdir()
        brief = projects.create({**self.data, "app_path": str(source)})["brief"]
        self.assertEqual(brief["app_path"], str(source))
        self.assertEqual(brief["app_path_source"], "project")

    def test_fallback_queries_only_selected_device_and_app(self):
        self.installed.pop("path")
        with patch.object(projects, "_command", return_value=str(self.app)) as command:
            brief = projects._brief(self.data)
            command.assert_called_once_with(["xcrun", "simctl", "get_app_container", "device-1", "example.app", "app"])
        self.assertEqual(brief["app_path"], str(self.app))

    def test_invalid_brief_does_not_create_directory(self):
        for change in ({"title": "  "}, {"scenario": ""}, {"layout": "wide"}, {"device": "missing"},
                       {"app": "unlisted"}, {"duration": 4}, {"duration": 181}, {"duration": 6.5},
                       {"duration": True}, {"app_path": "relative"}, {"approved": True}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                projects.create({**self.data, **change})
        self.assertFalse(self.runs.exists())

    def test_single_run_can_be_read_but_cannot_contain_another_run(self):
        project = projects.create(self.data)
        with patch.object(projects, "_root", return_value=Path(project["path"])):
            self.assertEqual(projects.list_projects(), [project])
            self.assertEqual(projects.get(project["id"]), project)
            with self.assertRaisesRegex(ValueError, "родительскую"):
                projects.create(self.data)

    def test_partial_runs_and_unrelated_paths_are_excluded(self):
        self.runs.mkdir()
        with patch.object(projects, "_run", side_effect=RuntimeError("failed")), self.assertRaises(RuntimeError):
            projects.create(self.data)
        self.assertEqual(list(self.runs.iterdir()), [])
        project = projects.create(self.data)
        (self.runs / "alias").symlink_to(project["path"])
        self.assertEqual(projects.list_projects(), [project])
        with self.assertRaises(FileNotFoundError):
            projects.get("alias")
        for name in ("..", "../x", "/tmp", ""):
            with self.assertRaises(ValueError):
                projects.get(name)


if __name__ == "__main__":
    unittest.main()
