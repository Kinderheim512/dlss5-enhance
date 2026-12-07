"""Which GPU vendor this machine has, and what that allows.

DLSS 5 only runs on NVIDIA (D3D12 + NGX). The Topaz engine runs on any GPU, but
its hardware encoders are NVIDIA-only: on AMD or Intel the second pass has to
encode in software, which needs a real ffmpeg.
"""

from __future__ import annotations

import subprocess
from collections.abc import Callable

from .spawn import run_hidden

NVIDIA = "nvidia"
AMD = "amd"
INTEL = "intel"
UNKNOWN = "unknown"

WMI_COMMAND = [
    "powershell",
    "-NoProfile",
    "-Command",
    "Get-CimInstance Win32_VideoController | Select-Object -ExpandProperty Name",
]

_cache: str | None = None

Runner = Callable[..., subprocess.CompletedProcess]


def _from_nvidia_smi(run: Runner) -> str | None:
    try:
        result = run(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"], timeout=20
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return NVIDIA if (result.stdout or "").strip() else None


def _from_wmi(run: Runner) -> str:
    try:
        result = run(WMI_COMMAND, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return UNKNOWN
    names = (result.stdout or "").lower()
    if "nvidia" in names:
        return NVIDIA
    if "amd" in names or "radeon" in names:
        return AMD
    if "intel" in names:
        return INTEL
    return UNKNOWN


def detect(run: Runner = run_hidden, refresh: bool = False) -> str:
    """The vendor of the primary GPU; cached, because it is asked often."""
    global _cache
    if _cache is not None and not refresh:
        return _cache
    _cache = _from_nvidia_smi(run) or _from_wmi(run)
    return _cache


def reset() -> None:
    """Forget the cached vendor (tests, and after a driver change)."""
    global _cache
    _cache = None


def is_nvidia(vendor: str | None = None) -> bool:
    return (vendor or detect()) == NVIDIA
