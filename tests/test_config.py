import os
import tempfile
import unittest
from pathlib import Path

from dlss5_enhance.config import load_config
from dlss5_enhance.errors import UsageError


class ConfigTests(unittest.TestCase):
    def test_defaults_without_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = load_config(path=Path(tmp) / "absent.yaml", base_dir=Path(tmp))
        self.assertEqual(config.comfy.port, 8188)
        self.assertEqual(config.comfy.host, "127.0.0.1")
        self.assertEqual(config.processing.extensions, ("mp4", "mov", "mkv", "webm"))
        self.assertEqual(config.processing.timeout, 1200.0)
        self.assertIsNone(config.config_path)

    def test_yaml_overrides_defaults_and_cli_overrides_yaml(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "config.yaml").write_text(
                "comfy:\n  port: 9999\nprocessing:\n  quality: high\n  timeout: 30\n"
                "  output: sorties\n",
                encoding="utf-8",
            )
            config = load_config(
                path=base / "config.yaml",
                overrides={"processing": {"codec": "h264", "timeout": 45}},
                base_dir=base,
            )
        self.assertEqual(config.comfy.port, 9999)
        self.assertEqual(config.processing.quality, "high")
        self.assertEqual(config.processing.codec, "h264")
        self.assertEqual(config.processing.timeout, 45.0)
        self.assertEqual(config.processing.output, base / "sorties")

    def test_relative_paths_resolve_against_config_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "config.yaml").write_text(
                "workflow:\n  path: mes_workflows/du_jour.json\nlogging:\n  dir: mes_logs\n",
                encoding="utf-8",
            )
            config = load_config(path=base / "config.yaml", base_dir=base)
        self.assertEqual(config.workflow.path, base / "mes_workflows" / "du_jour.json")
        self.assertEqual(config.log_dir, base / "mes_logs")

    @unittest.skipUnless(os.name == "nt", "Windows path semantics")
    def test_absolute_paths_are_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "config.yaml").write_text(
                "processing:\n  output: D:/rendus\n", encoding="utf-8"
            )
            config = load_config(path=base / "config.yaml", base_dir=base)
        self.assertEqual(config.processing.output, Path("D:/rendus"))

    def test_invalid_yaml_is_a_usage_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "config.yaml").write_text("comfy: [unclosed\n", encoding="utf-8")
            with self.assertRaises(UsageError):
                load_config(path=base / "config.yaml", base_dir=base)

    def test_non_mapping_top_level_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "config.yaml").write_text("- a\n- b\n", encoding="utf-8")
            with self.assertRaises(UsageError):
                load_config(path=base / "config.yaml", base_dir=base)

    def test_zero_timeout_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "config.yaml").write_text("processing:\n  timeout: 0\n", encoding="utf-8")
            with self.assertRaises(UsageError):
                load_config(path=base / "config.yaml", base_dir=base)

    def test_server_command_contains_listen_and_port(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            config = load_config(path=base / "absent.yaml", base_dir=base, detect_comfy=False)
        command = config.comfy.server_command()
        self.assertIn("--listen", command)
        self.assertIn("127.0.0.1", command)
        self.assertIn("--port", command)
        self.assertIn("8188", command)
        self.assertNotIn("--extra-model-paths-config", command)
        self.assertEqual(config.comfy.base_url, "http://127.0.0.1:8188")
        self.assertEqual(config.comfy.ws_url, "ws://127.0.0.1:8188/ws")
        self.assertFalse(config.installed)

    def test_server_command_uses_the_configured_interpreter(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            python = base / "tools" / "python.exe"
            python.parent.mkdir()
            python.write_bytes(b"x")
            (base / "config.yaml").write_text(
                f"comfy:\n  python: {python}\n  port: 9000\n", encoding="utf-8"
            )
            config = load_config(path=base / "config.yaml", base_dir=base, detect_comfy=False)
            command = config.comfy.server_command()
            self.assertTrue(os.path.samefile(command[0], python))
            self.assertIn("9000", command)

    def test_an_impossible_port_is_refused(self):
        from dlss5_enhance.errors import UsageError

        for port in (0, 70000):
            with tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                (base / "config.yaml").write_text(
                    f"comfy:\n  port: {port}\n", encoding="utf-8"
                )
                with self.assertRaises(UsageError):
                    load_config(path=base / "config.yaml", detect_comfy=False)

    def test_negative_numbers_are_refused(self):
        from dlss5_enhance.errors import UsageError

        for key in ("max_frames", "max_restarts", "topaz_height"):
            with tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                (base / "config.yaml").write_text(
                    f"processing:\n  {key}: -1\n", encoding="utf-8"
                )
                with self.assertRaises(UsageError):
                    load_config(path=base / "config.yaml", detect_comfy=False)

    def test_a_dead_interpreter_falls_back_to_the_one_under_root(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "main.py").write_text("", encoding="utf-8")
            venv = base / ".venv" / "Scripts"
            venv.mkdir(parents=True)
            (venv / "python.exe").write_bytes(b"x")
            (base / "config.yaml").write_text(
                f"comfy:\n  root: {base}\n  python: {base / 'gone' / 'python.exe'}\n",
                encoding="utf-8",
            )
            config = load_config(path=base / "config.yaml", detect_comfy=False)
            self.assertTrue(os.path.samefile(config.comfy.python, venv / "python.exe"))

    def test_a_dead_comfy_root_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "config.yaml").write_text(
                f"comfy:\n  root: {base / 'gone'}\n", encoding="utf-8"
            )
            config = load_config(path=base / "config.yaml", detect_comfy=False)
            self.assertIsNone(config.comfy.root)

    def test_a_dead_ffmpeg_path_falls_back_to_the_node_pack(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "main.py").write_text("", encoding="utf-8")
            tools = base / "custom_nodes" / "ComfyUI-DLSS5-Enhancer" / "ffmpeg" / "bin"
            tools.mkdir(parents=True)
            (tools / "ffmpeg.exe").write_bytes(b"x")
            (base / "config.yaml").write_text(
                f"comfy:\n  root: {base}\n  ffmpeg: {base / 'gone' / 'ffmpeg.exe'}\n",
                encoding="utf-8",
            )
            config = load_config(path=base / "config.yaml", detect_comfy=False)
            self.assertEqual(config.comfy.ffmpeg, tools / "ffmpeg.exe")

    def test_the_engine_defaults_to_dlss5(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            config = load_config(path=base / "absent.yaml", base_dir=base)
        self.assertEqual(config.processing.engine, "dlss5")
        self.assertEqual(config.processing.topaz_model, "prob-4")

    def test_the_engine_and_topaz_model_come_from_the_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "config.yaml").write_text(
                "processing:\n  engine: topaz\n  topaz_model: rhea-1\n  topaz_height: 1080\n",
                encoding="utf-8",
            )
            config = load_config(path=base / "config.yaml")
            self.assertEqual(config.processing.engine, "topaz")
            self.assertEqual(config.processing.topaz_model, "rhea-1")
            self.assertEqual(config.processing.topaz_height, 1080)

    def test_a_preset_can_switch_the_engine(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "config.yaml").write_text(
                "presets:\n  tp:\n    label: Topaz\n    upscaling_mode: 2x\n"
                "    engine: topaz\n    topaz_model: iris-3\n"
                "run:\n  preset: tp\n",
                encoding="utf-8",
            )
            config = load_config(path=base / "config.yaml")
            self.assertEqual(config.processing.engine, "topaz")
            self.assertEqual(config.processing.topaz_model, "iris-3")

    def test_ffmpeg_falls_back_to_the_one_the_node_pack_ships(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "main.py").write_text("", encoding="utf-8")
            node = base / "custom_nodes" / "ComfyUI-DLSS5-Enhancer"
            tools = node / "ffmpeg" / "bin"
            tools.mkdir(parents=True)
            (tools / "ffmpeg.exe").write_bytes(b"x")
            (tools / "ffprobe.exe").write_bytes(b"x")
            (base / "config.yaml").write_text(
                f"comfy:\n  root: {base}\n", encoding="utf-8"
            )
            config = load_config(path=base / "config.yaml")
            self.assertEqual(config.comfy.ffmpeg, tools / "ffmpeg.exe")
            self.assertEqual(config.comfy.ffprobe, tools / "ffprobe.exe")

    def test_a_configured_ffmpeg_wins_over_the_bundled_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            tools = base / "custom_nodes" / "ComfyUI-DLSS5-Enhancer" / "ffmpeg" / "bin"
            tools.mkdir(parents=True)
            (tools / "ffmpeg.exe").write_bytes(b"x")
            mine = base / "my-ffmpeg.exe"
            mine.write_bytes(b"x")
            (base / "config.yaml").write_text(
                f"comfy:\n  root: {base}\n  ffmpeg: my-ffmpeg.exe\n", encoding="utf-8"
            )
            config = load_config(path=base / "config.yaml")
            self.assertTrue(
                os.path.samefile(config.comfy.ffmpeg, mine),
                f"{config.comfy.ffmpeg} != {mine}",
            )

    @unittest.skipUnless(os.name == "nt", "the Downloads fallback is Windows-shaped")
    def test_output_defaults_to_downloads_and_workflow_to_the_example(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            config = load_config(path=base / "absent.yaml", base_dir=base)
        self.assertEqual(config.processing.output, Path.home() / "Downloads")
        self.assertEqual(
            config.workflow.path, base / "workflows" / "exemple_dlss5_video.json"
        )


if __name__ == "__main__":
    unittest.main()
