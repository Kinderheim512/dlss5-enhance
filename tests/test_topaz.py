import json
import tempfile
import unittest
from pathlib import Path

from dlss5_enhance import topaz
from dlss5_enhance.errors import UsageError


class PlanTests(unittest.TestCase):
    def test_double_upscale_is_exact(self):
        result = topaz.plan(480, 270, 540, (1, 2, 4))
        self.assertEqual((result.width, result.height), (480, 270))
        self.assertEqual(result.factor, 2)
        self.assertEqual((result.out_width, result.out_height), (960, 540))

    def test_quadruple_upscale_reaches_1080p(self):
        result = topaz.plan(480, 270, 1080, (1, 2, 4))
        self.assertEqual(result.factor, 4)
        self.assertEqual((result.out_width, result.out_height), (1920, 1080))

    def test_a_target_between_two_steps_uses_the_lower_one(self):
        result = topaz.plan(480, 270, 400, (1, 2, 4))
        self.assertEqual(result.factor, 1)
        self.assertEqual(result.out_height, 400)

    def test_width_is_a_multiple_of_sixteen(self):
        result = topaz.plan(1918, 1078, 1080, (1, 2))
        self.assertEqual(result.out_width % 16, 0)
        self.assertEqual(result.out_height, 1080)

    def test_target_height_is_always_even(self):
        result = topaz.plan(480, 270, 541, (1, 2))
        self.assertEqual(result.out_height % 2, 0)

    def test_unknown_scale_list_falls_back_to_one(self):
        result = topaz.plan(480, 270, 540, ())
        self.assertEqual(result.factor, 1)


class ModelTests(unittest.TestCase):
    def test_normalise_defaults_to_proteus(self):
        self.assertEqual(topaz.normalise_model(None), "prob-4")
        self.assertEqual(topaz.normalise_model("PROB-4"), "prob-4")

    def test_unknown_model_is_a_usage_error(self):
        with self.assertRaises(UsageError):
            topaz.normalise_model("nope-9")

    def test_scales_come_from_the_descriptor(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "prob-4.json").write_text(
                json.dumps(
                    {"backends": {"coreml": {"scales": {"1": {}, "2": {}, "4": {}}}}}
                ),
                encoding="utf-8",
            )
            self.assertEqual(topaz.allowed_scales("prob-4", (base,)), (1, 2, 4))

    def test_scales_fall_back_to_the_static_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(topaz.allowed_scales("prob-4", (Path(tmp),)), (1, 2, 4))
            self.assertEqual(topaz.allowed_scales("nyx-3", (Path(tmp),)), (1, 2))

    def test_weights_are_matched_by_their_versioned_prefix(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            self.assertFalse(topaz.weights_present("prob-4", (base,)))
            (base / "prob-v4-fgnet-fp32-480x384-2x.tz").write_bytes(b"x")
            self.assertTrue(topaz.weights_present("prob-4", (base,)))
            self.assertFalse(topaz.weights_present("rhea-1", (base,)))


class ProgressTests(unittest.TestCase):
    def test_the_ffmpeg_progress_block_is_parsed(self):
        self.assertAlmostEqual(topaz._progress_seconds("out_time_us=1500000"), 1.5)
        self.assertIsNone(topaz._progress_seconds("frame=12"))
        self.assertIsNone(topaz._progress_seconds("out_time_us=oops"))

    def test_both_passes_stream_their_progress(self):
        plan_value = topaz.plan(480, 270, 540, (1, 2, 4))
        first = topaz.build_first_pass(
            Path("ffmpeg.exe"), Path("in.mp4"), Path("tmp.mov"), "prob-4", plan_value
        )
        second = topaz.build_second_pass(
            Path("ffmpeg.exe"), Path("tmp.mov"), Path("out.mkv"), "H.264", "Best"
        )
        for command in (first, second):
            self.assertIn("-progress", command)
            self.assertIn("pipe:1", command)
            self.assertIn("-nostats", command)

    def test_cancellation_is_not_retried_with_the_system_ffmpeg(self):
        from unittest import mock

        plan_value = topaz.plan(480, 270, 540, (1, 2, 4))
        tools = topaz.Tools(ffmpeg=Path("ffmpeg.exe"), ffprobe=None, model_dirs=())
        calls = []

        def fake_run(command, timeout, on_progress=None, cancelled=None):
            calls.append(command)
            raise topaz.TopazCancelled("stopped")

        with mock.patch.object(topaz, "run", fake_run), self.assertRaises(
            topaz.TopazCancelled
        ):
            topaz.upscale(
                tools,
                Path("in.mp4"),
                Path("out.mkv"),
                "prob-4",
                plan_value,
                "H.264",
                "Best",
            )
        self.assertEqual(len(calls), 1)


class CatalogueTests(unittest.TestCase):
    def test_every_model_has_a_real_name_and_a_summary(self):
        for model in topaz.MODELS.values():
            self.assertTrue(model.label)
            self.assertTrue(model.summary)
            self.assertTrue(model.detail)
            self.assertIn(model.label, model.display)

    def test_the_dropdown_order_starts_with_the_default(self):
        choices = topaz.model_choices()
        self.assertEqual(choices[0], topaz.MODELS[topaz.DEFAULT_MODEL].display)

    def test_the_id_is_recovered_from_any_form(self):
        self.assertEqual(topaz.model_id("prob-4"), "prob-4")
        self.assertEqual(topaz.model_id("Proteus"), "prob-4")
        self.assertEqual(
            topaz.model_id("Rhea — medium quality, more detail"), "rhea-1"
        )
        self.assertIsNone(topaz.model_id("nope"))

    def test_describe_mentions_scales_and_weights(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            text = topaz.describe("prob-4", (base,))
            self.assertIn("All-round", text)
            self.assertIn("x2", text)
            self.assertIn("missing", text)
            (base / "prob-v4-fp32.tz").write_bytes(b"x")
            self.assertIn("ready", topaz.describe("prob-4", (base,)))


class FetchTests(unittest.TestCase):
    def test_only_the_missing_models_are_fetched(self):
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / "prob-v4-fp32.tz").write_bytes(b"x")
            tools = topaz.Tools(ffmpeg=Path("ffmpeg.exe"), ffprobe=None, model_dirs=(base,))
            calls = []

            def fake(command, timeout=0):
                calls.append(command)
                (base / "rhea-v1-fp32.tz").write_bytes(b"x")
                return type("Result", (), {"returncode": 0, "stderr": ""})()

            with mock.patch.object(topaz, "run_hidden", fake):
                results = topaz.fetch_models(tools, ["prob-4", "rhea-1"])

            self.assertEqual(len(calls), 1)
            self.assertIn("model=rhea-1", " ".join(calls[0]))
            self.assertTrue(results["prob-4"])
            self.assertTrue(results["rhea-1"])


class CommandTests(unittest.TestCase):
    def plan_value(self):
        return topaz.plan(480, 270, 540, (1, 2, 4))

    def test_filter_chain_asks_for_the_integer_step_then_lanczos(self):
        chain = topaz.filter_chain("prob-4", self.plan_value())
        self.assertIn("tvai_up=model=prob-4:scale=2", chain)
        self.assertIn("scale=960:540:flags=lanczos", chain)

    def test_first_pass_writes_prores(self):
        command = topaz.build_first_pass(
            Path("ffmpeg.exe"), Path("in.mp4"), Path("tmp.mov"), "prob-4", self.plan_value()
        )
        self.assertEqual(command[0], "ffmpeg.exe")
        self.assertIn("prores_ks", command)
        self.assertEqual(command[-1], "tmp.mov")

    def test_second_pass_uses_nvenc_by_default(self):
        command = topaz.build_second_pass(
            Path("ffmpeg.exe"), Path("tmp.mov"), Path("out.mp4"), "H.264", "Best"
        )
        self.assertIn("h264_nvenc", command)
        self.assertIn("22", command)
        self.assertEqual(command[-1], "out.mp4")

    def test_second_pass_software_uses_libx264(self):
        command = topaz.build_second_pass(
            Path("ffmpeg.exe"), Path("tmp.mov"), Path("out.mp4"), "H.264", "Best", software=True
        )
        self.assertIn("libx264", command)
        self.assertIn("-crf", command)

    def test_audio_gain_is_applied_in_the_second_pass_only(self):
        command = topaz.build_second_pass(
            Path("ffmpeg.exe"), Path("tmp.mov"), Path("out.mp4"), "H.264", "Best", gain_db=-3
        )
        self.assertIn("volume=-3dB", command)

    def test_output_extension_follows_the_container(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "clip.mp4"
            path = topaz.output_path(source, Path(tmp), "MOV")
            self.assertEqual(path.suffix, ".mov")
            self.assertTrue(path.name.startswith("clip_"))


class DetectionTests(unittest.TestCase):
    def test_a_configured_path_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            exe = base / "ffmpeg.exe"
            exe.write_bytes(b"x")
            self.assertEqual(topaz.find_ffmpeg(None, base), exe)

    def test_the_app_folder_is_used_next(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp)
            local = app / topaz.APP_SUBDIR
            local.mkdir()
            exe = local / "ffmpeg.exe"
            exe.write_bytes(b"x")
            self.assertEqual(topaz.find_ffmpeg(app, None), exe)

    def test_the_configured_path_is_tried_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            app = base / "app"
            (app / topaz.APP_SUBDIR).mkdir(parents=True)
            (app / topaz.APP_SUBDIR / "ffmpeg.exe").write_bytes(b"x")
            configured = base / "elsewhere" / "ffmpeg.exe"
            configured.parent.mkdir()
            configured.write_bytes(b"x")
            candidates = topaz.candidate_paths(app, configured)
            self.assertEqual(candidates[0], configured)
            self.assertEqual(candidates[1], app / topaz.APP_SUBDIR / "ffmpeg.exe")


if __name__ == "__main__":
    unittest.main()
