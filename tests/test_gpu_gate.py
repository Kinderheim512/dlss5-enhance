import logging
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from dlss5_enhance import doctor, gpu, topaz
from dlss5_enhance.config import load_config
from dlss5_enhance.errors import UsageError
from dlss5_enhance.runner import Orchestrator
from dlss5_enhance.sink import CollectSink


def orchestrator(tmp: str, engine: str) -> Orchestrator:
    base = Path(tmp)
    (base / "config.yaml").write_text(
        f"processing:\n  engine: {engine}\n  output: out\n", encoding="utf-8"
    )
    config = load_config(path=base / "config.yaml", detect_comfy=False)
    return Orchestrator(
        config=config, logger=logging.getLogger("test"), sink=CollectSink(), mode="video"
    )


class Dlss5GateTests(unittest.TestCase):
    def test_a_non_nvidia_machine_is_refused_before_anything_starts(self):
        with tempfile.TemporaryDirectory() as tmp:
            instance = orchestrator(tmp, "dlss5")
            with mock.patch.object(gpu, "detect", return_value=gpu.AMD), self.assertRaises(
                UsageError
            ) as caught:
                instance.run([Path("clip.mp4")], False)
        self.assertIn("NVIDIA", str(caught.exception))
        self.assertIn("amd", str(caught.exception))


class TopazSoftwareTests(unittest.TestCase):
    def plan(self):
        return topaz.plan(480, 270, 540, (1, 2, 4))

    def test_force_software_uses_the_bundled_ffmpeg(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            app = base / "app"
            target = app / "ffmpeg" / "bin" / "ffmpeg.exe"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"x")
            tools = topaz.Tools(
                ffmpeg=Path("topaz-ffmpeg.exe"), ffprobe=None, model_dirs=()
            )
            calls = []

            def fake_run(command, timeout, on_progress=None, cancelled=None):
                calls.append(command)
                return 0

            with mock.patch.object(topaz, "run", fake_run):
                topaz.upscale(
                    tools,
                    base / "in.mp4",
                    base / "out.mkv",
                    "prob-4",
                    self.plan(),
                    "H.264",
                    "Best",
                    force_software=True,
                    app_root=app,
                )

            self.assertEqual(len(calls), 2)
            self.assertEqual(calls[0][0], "topaz-ffmpeg.exe")
            self.assertEqual(calls[1][0], str(target))
            self.assertIn("libx264", calls[1])

    def test_force_software_without_any_ffmpeg_says_what_to_do(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            tools = topaz.Tools(ffmpeg=Path("ffmpeg.exe"), ffprobe=None, model_dirs=())
            with (
                mock.patch.object(topaz, "run", lambda *a, **k: 0),
                mock.patch.object(topaz, "system_ffmpeg", return_value=None),
                self.assertRaises(UsageError) as caught,
            ):
                topaz.upscale(
                    tools,
                    base / "in.mp4",
                    base / "out.mkv",
                    "prob-4",
                    self.plan(),
                    "H.264",
                    "Best",
                    force_software=True,
                    app_root=base,
                )
        self.assertIn("ProRes", str(caught.exception))

    def test_prores_never_needs_a_software_ffmpeg(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            tools = topaz.Tools(ffmpeg=Path("ffmpeg.exe"), ffprobe=None, model_dirs=())
            calls = []
            with mock.patch.object(
                topaz, "run", lambda c, t, on_progress=None, cancelled=None: calls.append(c) or 0
            ):
                topaz.upscale(
                    tools,
                    base / "in.mp4",
                    base / "out.mov",
                    "prob-4",
                    self.plan(),
                    "ProRes Proxy",
                    "Best",
                    force_software=True,
                    app_root=base,
                )
        self.assertEqual(len(calls), 2)
        self.assertIn("prores_ks", calls[1])

    def test_the_bundled_ffmpeg_is_found_before_the_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp)
            target = app / "ffmpeg" / "bin" / "ffmpeg.exe"
            target.parent.mkdir(parents=True)
            target.write_bytes(b"x")
            self.assertEqual(topaz.system_ffmpeg(app), target)


class DoctorVendorTests(unittest.TestCase):
    def test_a_non_nvidia_gpu_is_a_warning_not_a_blocker(self):
        with mock.patch.object(gpu, "detect", return_value=gpu.INTEL):
            check = doctor.check_gpu()
        self.assertTrue(check.ok)
        self.assertTrue(check.warning)
        self.assertIn("intel", check.detail)

    def test_a_warning_check_counts_as_usable(self):
        self.assertTrue(doctor.Check("d.gpu", doctor.WARN, "x").ok)
        self.assertTrue(doctor.Check("d.gpu", doctor.WARN, "x").warning)
        self.assertFalse(doctor.Check("d.gpu", doctor.MISSING, "x").ok)
        self.assertFalse(doctor.Check("d.gpu", doctor.OK, "x").warning)


if __name__ == "__main__":
    unittest.main()
