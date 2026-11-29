"""Topaz Video AI as an alternative upscale engine.

The ffmpeg shipped with Topaz Video AI carries the `tvai_up` filter. It has no
libx264/libx265, and its hardware encoders refuse to open when `tvai_up` is
upstream of them, so the job runs in two passes: Topaz writes a ProRes master,
then a second ffmpeg turns that into the requested codec.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from collections.abc import Iterable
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

MODELS: dict[str, str] = {
    "prob-4": "Proteus - general purpose: cleans, denoises and upscales. The default.",
    "rhea-1": "Rhea - more fine detail, slower.",
    "iris-3": "Iris - faces: prefer it on close-ups.",
    "nyx-3": "Nyx - denoise mostly, upscales little.",
    "ghq-5": "Gaia HQ - rendered 3D and animation.",
}

DEFAULT_MODEL = "prob-4"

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


def normalise_model(value: object) -> str:
    name = str(value or "").strip().lower()
    if not name:
        return DEFAULT_MODEL
    if name not in MODELS:
        raise UsageError(tr("tp.model_unknown", name=value, options=", ".join(MODELS)))
    return name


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


def system_ffmpeg() -> Path | None:
    found = shutil.which("ffmpeg")
    return Path(found) if found else None


def run(command: list[str], timeout: float) -> subprocess.CompletedProcess:
    try:
        return run_hidden(command, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise UsageError(tr("tp.failed", error=exc)) from exc


def upscale(
    tools: Tools,
    source: Path,
    destination: Path,
    model: str,
    plan_value: Plan,
    codec: str,
    quality: str,
    timeout: float = 3600.0,
    gain_db: float = 0.0,
    logger=None,
) -> Path:
    """Two passes: Topaz to a ProRes master, then the requested codec."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(f"_{destination.stem}.mov")
    first = build_first_pass(tools.ffmpeg, source, temporary, model, plan_value)
    if logger is not None:
        logger.info(tr("tp.pass", number=1, model=model, factor=plan_value.factor))
    result = run(first, timeout)
    if result.returncode != 0:
        temporary.unlink(missing_ok=True)
        raise UsageError(tr("tp.failed", error=_last_line(result)))
    try:
        second = build_second_pass(
            tools.ffmpeg, temporary, destination, codec, quality, gain_db=gain_db
        )
        if logger is not None:
            logger.info(tr("tp.pass", number=2, model=model, factor=plan_value.factor))
        result = run(second, timeout)
        if result.returncode != 0:
            fallback = system_ffmpeg()
            if fallback is None:
                raise UsageError(tr("tp.failed", error=_last_line(result)))
            if logger is not None:
                logger.warning(tr("tp.software_fallback"))
            result = run(
                build_second_pass(
                    fallback, temporary, destination, codec, quality, software=True,
                    gain_db=gain_db,
                ),
                timeout,
            )
            if result.returncode != 0:
                raise UsageError(tr("tp.failed", error=_last_line(result)))
    finally:
        temporary.unlink(missing_ok=True)
    return Path(destination)


def _last_line(result: subprocess.CompletedProcess) -> str:
    lines = [line.strip() for line in (result.stderr or "").splitlines() if line.strip()]
    return lines[-1] if lines else f"exit code {result.returncode}"
