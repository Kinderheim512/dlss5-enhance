"""One archive to attach to a bug report: versions, checks, logs and config."""

from __future__ import annotations

import platform
import sys
import time
import zipfile
from pathlib import Path

from . import __version__
from .config import Config
from .doctor import report_lines
from .i18n import tr

MAX_LOG_FILES = 8
MAX_LOG_BYTES = 4 * 1024 * 1024


def _redact(text: str) -> str:
    """Strip the user's home directory: a diagnostic travels."""
    home = str(Path.home())
    return text.replace(home, "~").replace(home.replace("\\", "/"), "~")


def versions_text(config: Config) -> str:
    lines = [
        f"dlss5-enhance {__version__}",
        f"python {sys.version.split()[0]} ({platform.architecture()[0]})",
        f"platform {platform.platform()}",
        f"engine {config.processing.engine}",
        f"codec/container {config.processing.codec}/{config.processing.container}",
        f"comfy root {config.comfy.root}",
        f"workflow {config.workflow.path}",
        f"log dir {config.log_dir}",
    ]
    if config.processing.engine == "topaz":
        lines.append(f"topaz model {config.processing.topaz_model}")
    return _redact("\n".join(lines)) + "\n"


def export(config: Config, target: Path | None = None) -> Path:
    """Write a zip next to the logs and return its path."""
    target = Path(target) if target is not None else (
        config.log_dir / f"dlss5-diagnostics-{time.strftime('%Y%m%d-%H%M%S')}.zip"
    )
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        bundle.writestr("versions.txt", versions_text(config))
        bundle.writestr("checks.txt", _redact("\n".join(report_lines(config))) + "\n")
        if config.config_path is not None and Path(config.config_path).is_file():
            bundle.writestr(
                "config.yaml",
                _redact(Path(config.config_path).read_text(encoding="utf-8")),
            )
        if config.log_dir.is_dir():
            logs = sorted(
                config.log_dir.glob("*.log"), key=lambda path: path.stat().st_mtime
            )[-MAX_LOG_FILES:]
            for log in logs:
                data = log.read_bytes()[-MAX_LOG_BYTES:]
                bundle.writestr(f"logs/{log.name}", _redact(data.decode("utf-8", "replace")))
    return target


def summary(target: Path) -> str:
    return tr("g.diagnostics_written", path=target)
