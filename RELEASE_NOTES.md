# dlss5-enhance 1.5.1

Upscale and enhance your videos and images on your own machine — with **NVIDIA
DLSS 5** through ComfyUI, or with **Topaz Video AI** locally, without ComfyUI.

## Download

- `DLSS5-Enhance-1.5.1.zip` — unzip it anywhere and run `DLSS5-Enhance.exe`.
  This is the recommended download: the folder is portable, `config.yaml` and the
  example workflows are included.
- `DLSS5-Enhance.exe` — the bare executable, if you already have the rest.

## What's new in 1.5.1

- **It now works on a machine without an NVIDIA GPU.** The Topaz engine used to
  fail at the second pass with a raw ffmpeg error, because it required NVENC and
  the portable package shipped no software encoder. The bundle now includes
  `ffmpeg\bin\ffmpeg.exe`, and the Topaz engine falls back to it automatically.
- **The GPU is detected and reported.** DLSS 5 on a non-NVIDIA machine is refused
  before anything is submitted, with a message naming the detected vendor instead
  of a crash later; `--doctor` says which encoder will be used.
- **ProRes/MOV always works**, on any GPU, with no extra download — the message
  says so when nothing else is available.
- The Topaz progress bar no longer prints an absurd negative percentage, and the
  GPU warning stays visible in the interface.

## What's new in 1.5.0

This release is the outcome of a full architecture review: the weaknesses it
found are fixed.

- **Topaz jobs no longer die on long clips.** The engine had inherited the
  20-minute DLSS 5 timeout; it now has its own (`--topaz-timeout`, 4 h per pass).
- **Topaz shows its progress and can be cancelled.** Both passes report a
  percentage and an ETA, and *Cancel* really stops the running ffmpeg instead of
  waiting for the end of the current file.
- **One zip for a bug report.** `--diagnostics` writes the versions, the
  installation checks, the configuration and the last logs, with your home
  directory replaced by `~`.
- **CI on every push** (`ruff` + the suite on Windows and Linux), and a version
  resource in the executable: Windows now shows `1.5.0` in the file properties.

### Security

- **Zip-slip closed** in the archive extraction: a member that would land outside
  the destination is refused, and the extracted size is capped.
- `7zr.exe` is verified against a pinned SHA-256, the node archive can be pinned
  to a commit, and the node's runtime installer runs with a timeout.

### Fixed

- `--doctor` follows the selected engine: with Topaz it checks Topaz, its model
  weights and the disk, instead of reporting ComfyUI as missing.
- A missing translation key (`j.stray_workers`) reached the log as a raw
  identifier; a test now refuses any `tr("…")` key absent from the catalogue.
- Logs rotate instead of growing forever; the configuration refuses an
  impossible port, negative counters and non-positive timeouts; GET requests are
  retried twice on transient gateway errors (never `POST /prompt`, so a job
  cannot be submitted twice).

## How the Topaz engine works

Topaz's ffmpeg has no libx264/libx265, and its hardware encoders refuse to open
when `tvai_up` is upstream of them. So a job runs in **two passes**: Topaz writes
a ProRes master, then a second ffmpeg encodes the codec you asked for. If the GPU
refuses, the tool retries with a system ffmpeg in software.

Topaz only accepts integer multipliers (Proteus: 1, 2 or 4). The tool takes the
largest one that does not exceed your target, then finishes with a lanczos step
to the exact size.

## Models

| Model | Scales | Use it for |
|---|---|---|
| `prob-4` — Proteus | x1, x2, x4 | default: compression, noise, detail, sharpening |
| `rhea-1` — Rhea | x1, x2, x4 | medium-quality sources, more fine detail |
| `iris-3` — Iris | x1, x2, x4 | low-quality sources, faces |
| `nyx-3` — Nyx | x1, x2 | denoise only |
| `ghq-5` — Gaia | x1, x2, x4 | already-clean sources, 3D and animation |

`--list-models` prints them with their weights state; `--fetch-models` downloads
what is missing.

## First run

Open **Setup…** (or run `DLSS5-Enhance.exe --cli --doctor`). It lists what is
present and what is missing, and installs what you allow it to download. With
the Topaz engine selected, none of the ComfyUI chain is required.

## Requirements

Windows, an NVIDIA RTX 20-series or newer with a current driver, and an
interactive desktop session (the DLSS 5 worker is a native D3D12 process). About
6 GB of free disk space for the DLSS 5 chain, about 1 GB for the portable Topaz
engine.

## Support the project

Renting a GPU through the links below supports the project at no extra cost to
you:

**👉 [RunPod — GPU by the hour](https://runpod.io?ref=76jvawoy)**

**👉 [Deploy the MiniMax H3 template on RunPod](https://console.runpod.io/hub/template/oa2vozqbum?ref=76jvawoy)**

## Notes

This tool orchestrates other projects and redistributes none of them: ComfyUI,
[ComfyUI-DLSS5-Enhancer](https://github.com/Blueforcer/ComfyUI-DLSS5-Enhancer)
and the DLSS 5 runtime are downloaded from their own repositories, under their
own licences. **Topaz Video AI** is a commercial product: its ffmpeg, its models
and its licence are not part of this repository — the portable script copies them
from your own installation, on your own machine. The tool is not affiliated with
NVIDIA, ReShade, RenoDX or Topaz Labs. MIT licensed — see the README for details.
