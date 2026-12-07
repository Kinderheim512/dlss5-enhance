"""Topaz Video AI as an alternative upscale engine.

The ffmpeg shipped with Topaz Video AI carries the `tvai_up` filter. It has no
libx264/libx265, and its hardware encoders refuse to open when `tvai_up` is
upstream of them, so the job runs in two passes: Topaz writes a ProRes master,
then a second ffmpeg turns that into the requested codec.
"""

from __future__ import annotations

import contextlib
import os
import shutil
import subprocess
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from .errors import UsageError
from .i18n import tr
from .outputs import sanitize_prefix
from .spawn import run_hidden

FFMPEG_NAME = "ffmpeg.exe"
FFPROBE_NAME = "ffprobe.exe"
ENV_VAR = "TOPAZ_FFMPEG"
APP_SUBDIR = "topaz"
INSTALL_FOLDER = Path("Topaz Labs LLC") / "Topaz Video AI"
LICENCE_NAME = "Topaz.lic"

@dataclass(frozen=True)
class Model:
    name: str
    label: str
    summary: str
    detail: str

    @property
    def display(self) -> str:
        return f"{self.label} — {self.summary}"


MODELS: dict[str, Model] = {
    "prob-4": Model(
        name="prob-4",
        label="Proteus",
        summary="all-round, tuneable (default)",
        detail=(
            "All-round model: reverses compression, removes noise, recovers detail "
            "and sharpens. The only one with tuning sliders."
        ),
    ),
    "rhea-1": Model(
        name="rhea-1",
        label="Rhea",
        summary="medium quality, more detail",
        detail=(
            "For medium-quality sources: keeps more fine detail than Proteus, "
            "and runs slower."
        ),
    ),
    "iris-3": Model(
        name="iris-3",
        label="Iris",
        summary="low quality, faces",
        detail=(
            "For low-quality sources, especially faces and close-ups: rebuilds "
            "features the encoder destroyed."
        ),
    ),
    "nyx-3": Model(
        name="nyx-3",
        label="Nyx",
        summary="denoise only (max x2)",
        detail=(
            "Denoises only and upscales at most 2x: use it to clean a noisy "
            "source, not to enlarge it."
        ),
    ),
    "ghq-5": Model(
        name="ghq-5",
        label="Gaia",
        summary="high quality, 3D/animation",
        detail=(
            "For already-clean sources: 3D renders and animation. Adds detail "
            "without trying to repair compression."
        ),
    ),
}

DEFAULT_MODEL = "prob-4"


class TopazCancelled(UsageError):
    """The user stopped the pass."""


class TopazTimeout(UsageError):
    """One pass exceeded its own budget."""

STATIC_SCALES: dict[str, tuple[int, ...]] = {
    "prob-4": (1, 2, 4),
    "rhea-1": (1, 2, 4),
    "iris-3": (1, 2, 4),
    "nyx-3": (1, 2),
    "ghq-5": (1, 2, 4),
}

QUALITY_CRF = {"Auto": 23, "Good": 20, "Best": 16, "Max": 12}
QUALITY_CQ = {"Auto": 30, "Good": 26, "Best": 22, "Max": 18}

HARDWARE_ENCODERS = {
    "H.264": "h264_nvenc",
    "HEVC": "hevc_nvenc",
    "AV1": "av1_nvenc",
    "ProRes Proxy": "prores_ks",
}
SOFTWARE_ENCODERS = {
    "H.264": "libx264",
    "HEVC": "libx265",
    "AV1": "libsvtav1",
    "ProRes Proxy": "prores_ks",
}
CONTAINER_EXTENSIONS = {"MP4": ".mp4", "MKV": ".mkv", "MOV": ".mov"}


@dataclass(frozen=True)
class Tools:
    ffmpeg: Path
    ffprobe: Path | None
    model_dirs: tuple[Path, ...]

    @property
    def licence(self) -> Path | None:
        for directory in self.model_dirs:
            candidate = directory / LICENCE_NAME
            if candidate.is_file():
                return candidate
        return None


@dataclass(frozen=True)
class Plan:
    width: int
    height: int
    factor: int
    out_width: int
    out_height: int


def _drive_roots() -> Iterable[Path]:
    for letter in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        root = Path(f"{letter}:/")
        with_context = root / INSTALL_FOLDER
        if with_context.is_dir():
            yield with_context


def candidate_paths(app_root: Path | None = None, configured: Path | None = None) -> list[Path]:
    """Every place an ffmpeg with `tvai_up` may live, most specific first."""
    candidates: list[Path] = []
    if configured is not None:
        path = Path(configured)
        candidates.append(path if path.suffix.lower() == ".exe" else path / FFMPEG_NAME)
    if app_root is not None:
        candidates.append(Path(app_root) / APP_SUBDIR / FFMPEG_NAME)
    from_env = os.environ.get(ENV_VAR)
    if from_env:
        path = Path(from_env)
        candidates.append(path if path.suffix.lower() == ".exe" else path / FFMPEG_NAME)
    for program_files in ("PROGRAMFILES", "PROGRAMFILES(X86)"):
        base = os.environ.get(program_files)
        if base:
            candidates.append(Path(base) / INSTALL_FOLDER / FFMPEG_NAME)
    for install in _drive_roots():
        candidates.append(install / FFMPEG_NAME)
    return candidates


def find_ffmpeg(app_root: Path | None = None, configured: Path | None = None) -> Path | None:
    for candidate in candidate_paths(app_root, configured):
        if candidate.is_file():
            return candidate
    return None


def models_dirs(ffmpeg: Path) -> tuple[Path, ...]:
    """Where the model descriptors and weights may live, most specific first."""
    folder = Path(ffmpeg).parent
    dirs = [folder / "models", folder]
    program_data = os.environ.get("PROGRAMDATA")
    if program_data:
        dirs.append(Path(program_data) / INSTALL_FOLDER / "models")
    return tuple(dirs)


def find_tools(app_root: Path | None = None, configured: Path | None = None) -> Tools | None:
    ffmpeg = find_ffmpeg(app_root, configured)
    if ffmpeg is None:
        return None
    probe = ffmpeg.with_name(FFPROBE_NAME)
    return Tools(
        ffmpeg=ffmpeg,
        ffprobe=probe if probe.is_file() else None,
        model_dirs=models_dirs(ffmpeg),
    )


def require_tools(app_root: Path | None = None, configured: Path | None = None) -> Tools:
    tools = find_tools(app_root, configured)
    if tools is None:
        raise UsageError(tr("tp.not_found"))
    return tools


def ensure_licence(tools: Tools) -> bool:
    """Copy a portable licence where the Topaz ffmpeg looks for it."""
    local = Path(tools.ffmpeg).parent / LICENCE_NAME
    if not local.is_file():
        return False
    program_data = os.environ.get("PROGRAMDATA")
    if not program_data:
        return False
    target_dir = Path(program_data) / INSTALL_FOLDER / "models"
    target = target_dir / LICENCE_NAME
    if target.is_file():
        return False
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(local, target)
    except OSError:
        return False
    return True


def model_choices() -> list[str]:
    """The dropdown entries: real name, then what the model is for."""
    return [model.display for model in MODELS.values()]


def model_id(value: object) -> str | None:
    """Accept the id, the label or the full dropdown entry."""
    text = str(value or "").strip()
    if not text:
        return None
    lowered = text.lower()
    if lowered in MODELS:
        return lowered
    for model in MODELS.values():
        if lowered in (model.label.lower(), model.display.lower()):
            return model.name
    return None


def normalise_model(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return DEFAULT_MODEL
    found = model_id(text)
    if found is None:
        raise UsageError(
            tr(
                "tp.model_unknown",
                name=value,
                options=", ".join(model.label for model in MODELS.values()),
            )
        )
    return found


def describe(model: str, model_dirs: Iterable[Path] = ()) -> str:
    """The full sentence plus the scales and the weights state."""
    info = MODELS[model]
    dirs = tuple(model_dirs)
    scales = allowed_scales(model, dirs) if dirs else STATIC_SCALES.get(model, (1, 2))
    text = (
        f"{info.label}: {info.detail} "
        f"Scales: {', '.join(f'x{scale}' for scale in scales)}."
    )
    if dirs:
        state = tr("tp.weights_ok_short") if weights_present(model, dirs) else tr(
            "tp.weights_missing"
        )
        text += f" Weights: {state}."
    return text


def fetch_models(
    tools: Tools,
    models: Iterable[str],
    timeout: float = 900.0,
) -> dict[str, bool]:
    """Download a model's weights by pushing one synthetic frame through it."""
    results: dict[str, bool] = {}
    for name in models:
        if weights_present(name, tools.model_dirs):
            results[name] = True
            continue
        command = [
            str(tools.ffmpeg),
            "-hide_banner",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=size=320x240:rate=1",
            "-frames:v",
            "1",
            "-vf",
            f"tvai_up=model={name}:scale=2",
            "-f",
            "null",
            "-",
        ]
        try:
            result = run_hidden(command, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired):
            results[name] = False
            continue
        results[name] = result.returncode == 0 and weights_present(name, tools.model_dirs)
    return results


def _weights_prefix(model: str) -> str:
    base, _, version = model.partition("-")
    return f"{base}-v{version}" if version else base


def weights_present(model: str, model_dirs: Iterable[Path]) -> bool:
    prefix = _weights_prefix(model)
    for directory in model_dirs:
        if not Path(directory).is_dir():
            continue
        if any(Path(directory).glob(f"{prefix}-*.tz")):
            return True
    return False


def descriptor(model: str, model_dirs: Iterable[Path]) -> dict | None:
    import json

    for directory in model_dirs:
        candidate = Path(directory) / f"{model}.json"
        if not candidate.is_file():
            continue
        try:
            payload = json.loads(candidate.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return payload if isinstance(payload, dict) else None
    return None


def allowed_scales(model: str, model_dirs: Iterable[Path]) -> tuple[int, ...]:
    """The integer multipliers that model accepts, from its descriptor when present."""
    payload = descriptor(model, model_dirs)
    if payload:
        found: set[int] = set()
        backends = payload.get("backends")
        if isinstance(backends, dict):
            for backend in backends.values():
                scales = backend.get("scales") if isinstance(backend, dict) else None
                if isinstance(scales, dict):
                    for key in scales:
                        if str(key).isdigit() and int(key) > 0:
                            found.add(int(key))
        if found:
            return tuple(sorted(found))
    return STATIC_SCALES.get(model, (1, 2))


def plan(
    width: int,
    height: int,
    target_height: int,
    scales: Iterable[int] = (1, 2, 4),
) -> Plan:
    """Geometry of the job: Topaz does an integer step, lanczos finishes."""
    width = max(2, int(width))
    height = max(2, int(height))
    target = max(2, int(target_height))
    ratio = target / height
    allowed = tuple(sorted(int(scale) for scale in scales if int(scale) > 0)) or (1,)
    factor = max([scale for scale in allowed if scale <= ratio] or [allowed[0]])
    out_height = max(2, target - target % 2)
    out_width = max(2, int(round(width * out_height / height / 16)) * 16)
    return Plan(
        width=width,
        height=height,
        factor=factor,
        out_width=out_width,
        out_height=out_height,
    )


def target_height_for(width: int, height: int, factor: float) -> int:
    scaled = int(round(height * float(factor)))
    return max(2, scaled - scaled % 2)


def filter_chain(model: str, plan_value: Plan, estimate: int = 20) -> str:
    return (
        f"tvai_up=model={model}:scale={plan_value.factor}:estimate={estimate},"
        f"scale={plan_value.out_width}:{plan_value.out_height}:flags=lanczos"
    )


PROGRESS_FLAGS = ["-progress", "pipe:1", "-nostats"]


def build_first_pass(
    ffmpeg: Path,
    source: Path,
    temporary: Path,
    model: str,
    plan_value: Plan,
    estimate: int = 20,
) -> list[str]:
    return [
        str(ffmpeg),
        "-hide_banner",
        "-y",
        *PROGRESS_FLAGS,
        "-i",
        str(source),
        "-vf",
        filter_chain(model, plan_value, estimate),
        "-c:v",
        "prores_ks",
        "-profile:v",
        "3",
        "-c:a",
        "pcm_s16le",
        str(temporary),
    ]


def _encoder_args(codec: str, quality: str, software: bool) -> list[str]:
    if codec == "ProRes Proxy":
        return ["-c:v", "prores_ks", "-profile:v", "3"]
    encoder = SOFTWARE_ENCODERS[codec] if software else HARDWARE_ENCODERS[codec]
    if software:
        args = ["-c:v", encoder, "-preset", "slow"]
        if encoder == "libsvtav1":
            args += ["-crf", str(QUALITY_CRF[quality])]
        else:
            args += ["-crf", str(QUALITY_CRF[quality])]
        return args
    return ["-c:v", encoder, "-preset", "p5", "-cq", str(QUALITY_CQ[quality])]


def build_second_pass(
    ffmpeg: Path,
    temporary: Path,
    destination: Path,
    codec: str,
    quality: str,
    software: bool = False,
    gain_db: float = 0.0,
) -> list[str]:
    audio = ["-c:a", "aac", "-b:a", "192k"]
    if gain_db:
        audio = ["-af", f"volume={gain_db}dB", *audio]
    return [
        str(ffmpeg),
        "-hide_banner",
        "-y",
        *PROGRESS_FLAGS,
        "-i",
        str(temporary),
        *_encoder_args(codec, quality, software),
        "-pix_fmt",
        "yuv420p",
        *audio,
        str(destination),
    ]


def output_path(source: Path, output_dir: Path, container: str) -> Path:
    extension = CONTAINER_EXTENSIONS.get(container, ".mkv")
    stamp = time.strftime("%Y%m%d-%H%M%S")
    target = Path(output_dir) / f"{sanitize_prefix(Path(source).stem)}_{stamp}{extension}"
    counter = 1
    while target.exists():
        target = Path(output_dir) / (
            f"{sanitize_prefix(Path(source).stem)}_{stamp}_{counter:03d}{extension}"
        )
        counter += 1
    return target


def system_ffmpeg(app_root: Path | None = None) -> Path | None:
    """A software ffmpeg (libx264/libx265), bundled first then on the PATH.

    The Topaz ffmpeg has no libx264: on a machine without NVENC this is the only
    way to encode anything other than ProRes.
    """
    if app_root is not None:
        root = Path(app_root)
        for candidate in (
            root / "ffmpeg" / "bin" / FFMPEG_NAME,
            root / "ffmpeg" / FFMPEG_NAME,
        ):
            if candidate.is_file():
                return candidate
    found = shutil.which("ffmpeg")
    return Path(found) if found else None


def _progress_seconds(line: str) -> float | None:
    """ffmpeg writes `out_time_us=1234567` in its progress block."""
    if not line.startswith("out_time_us="):
        return None
    value = line.partition("=")[2].strip()
    try:
        return int(value) / 1_000_000
    except ValueError:
        return None


def run(
    command: list[str],
    timeout: float,
    on_progress: Callable[[float], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
) -> int:
    """Run one ffmpeg pass, streaming its progress and honouring cancellation."""
    from .spawn import popen_hidden

    try:
        process = popen_hidden(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
    except OSError as exc:
        raise UsageError(tr("tp.failed", error=exc)) from exc

    tail: list[str] = []
    deadline = time.monotonic() + timeout
    try:
        assert process.stdout is not None
        for line in process.stdout:
            text = line.strip()
            if text:
                tail.append(text)
                del tail[:-20]
            seconds = _progress_seconds(text)
            if seconds is not None and on_progress is not None:
                on_progress(seconds)
            if cancelled is not None and cancelled():
                process.terminate()
                with contextlib.suppress(subprocess.TimeoutExpired):
                    process.wait(timeout=10)
                process.kill()
                raise TopazCancelled(tr("tp.cancelled"))
            if time.monotonic() > deadline:
                process.kill()
                raise TopazTimeout(tr("tp.timeout", seconds=int(timeout)))
        process.wait(timeout=30)
    except subprocess.TimeoutExpired as exc:
        process.kill()
        raise TopazTimeout(tr("tp.timeout", seconds=int(timeout))) from exc
    finally:
        with contextlib.suppress(OSError):
            if process.stdout is not None:
                process.stdout.close()

    if process.returncode != 0:
        raise UsageError(
            tr("tp.failed", error=tail[-1] if tail else f"exit code {process.returncode}")
        )
    return process.returncode


def upscale(
    tools: Tools,
    source: Path,
    destination: Path,
    model: str,
    plan_value: Plan,
    codec: str,
    quality: str,
    timeout: float = 14400.0,
    gain_db: float = 0.0,
    logger=None,
    on_progress: Callable[[int, float], None] | None = None,
    cancelled: Callable[[], bool] | None = None,
    force_software: bool = False,
    app_root: Path | None = None,
) -> Path:
    """Two passes: Topaz to a ProRes master, then the requested codec.

    *on_progress* receives (pass number, seconds of output produced), and
    *cancelled* is polled on every progress line so a long pass can be stopped.
    *force_software* skips the hardware encoder entirely: that is what a machine
    without NVENC needs, and it fails early with a clear message when no
    software ffmpeg is available either.
    """
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f"_{destination.stem}.mov")

    def report(pass_number: int):
        def handler(seconds: float) -> None:
            if on_progress is not None:
                on_progress(pass_number, seconds)

        return handler

    first = build_first_pass(tools.ffmpeg, source, temporary, model, plan_value)
    if logger is not None:
        logger.info(tr("tp.pass", number=1, model=model, factor=plan_value.factor))
    try:
        run(first, timeout, on_progress=report(1), cancelled=cancelled)
        if force_software and codec != "ProRes Proxy":
            software = system_ffmpeg(app_root)
            if software is None:
                raise UsageError(tr("tp.no_software_encoder", codec=codec))
            if logger is not None:
                logger.info(tr("tp.pass", number=2, model=model, factor=plan_value.factor))
                logger.warning(tr("tp.software_fallback"))
            run(
                build_second_pass(
                    software,
                    temporary,
                    destination,
                    codec,
                    quality,
                    software=True,
                    gain_db=gain_db,
                ),
                timeout,
                on_progress=report(2),
                cancelled=cancelled,
            )
            return destination
        second = build_second_pass(
            tools.ffmpeg, temporary, destination, codec, quality, gain_db=gain_db
        )
        if logger is not None:
            logger.info(tr("tp.pass", number=2, model=model, factor=plan_value.factor))
        try:
            run(second, timeout, on_progress=report(2), cancelled=cancelled)
        except (TopazCancelled, TopazTimeout):
            raise
        except UsageError:
            fallback = system_ffmpeg(app_root)
            if fallback is None:
                raise UsageError(
                    tr("tp.no_software_encoder", codec=codec)
                ) from None
            if logger is not None:
                logger.warning(tr("tp.software_fallback"))
            run(
                build_second_pass(
                    fallback,
                    temporary,
                    destination,
                    codec,
                    quality,
                    software=True,
                    gain_db=gain_db,
                ),
                timeout,
                on_progress=report(2),
                cancelled=cancelled,
            )
    finally:
        temporary.unlink(missing_ok=True)
    return Path(destination)
