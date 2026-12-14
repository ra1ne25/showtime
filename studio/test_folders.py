import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import folders
import studio_core as core


class FolderTests(unittest.TestCase):
    def test_live_switch_and_invalid_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            run = base / "Проект 1"
            run.mkdir()
            (run / "run.json").write_text("{}")
            exports = base / "exports"
            exports.mkdir()
            with patch.object(folders, "CONFIG", base / "config.json"):
                paths = folders.set_folders(str(run), str(exports))
                self.assertEqual(core.list_runs()[0]["run_id"], run.name)
                self.assertEqual(core.find_run(run.name), run)
                with self.assertRaises(ValueError):
                    folders.set_folders(exports="missing")
                self.assertEqual(folders.get_folders(), paths)
                folders.set_folders(runs=str(base))
                self.assertEqual(core.find_run(run.name), run)
                self.assertEqual(core.exports_root(), exports)
