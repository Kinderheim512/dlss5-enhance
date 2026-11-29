import tempfile
import unittest
import zipfile
from pathlib import Path

from dlss5_enhance.config import load_config
from dlss5_enhance.diagnostics import export


class ExportTests(unittest.TestCase):
    def test_the_archive_carries_versions_checks_config_and_logs(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "config.yaml").write_text("processing:\n  output: out\n", encoding="utf-8")
            logs = base / "logs"
            logs.mkdir()
            (logs / "dlss5-enhance-20260101.log").write_text("hello\n", encoding="utf-8")
            config = load_config(path=base / "config.yaml", detect_comfy=False)
            target = export(config, base / "diag.zip")
            self.assertTrue(target.is_file())
            with zipfile.ZipFile(target) as bundle:
                names = set(bundle.namelist())
                self.assertIn("versions.txt", names)
                self.assertIn("checks.txt", names)
                self.assertIn("config.yaml", names)
                self.assertIn("logs/dlss5-enhance-20260101.log", names)
                versions = bundle.read("versions.txt").decode()
            self.assertIn("dlss5-enhance", versions)
            self.assertIn("engine dlss5", versions)

    def test_the_home_directory_is_redacted(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            config = load_config(path=base / "absent.yaml", base_dir=base, detect_comfy=False)
            target = export(config, base / "diag.zip")
            with zipfile.ZipFile(target) as bundle:
                text = bundle.read("versions.txt").decode()
            self.assertNotIn(str(Path.home()), text)


if __name__ == "__main__":
    unittest.main()
