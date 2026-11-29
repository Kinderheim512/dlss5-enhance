# dlss5-enhance 1.4.2

Upscale and enhance your videos and images on your own machine — with **NVIDIA
DLSS 5** through ComfyUI, or with **Topaz Video AI** locally, without ComfyUI.

## Download

- `DLSS5-Enhance-1.4.2.zip` — unzip it anywhere and run `DLSS5-Enhance.exe`.
  This is the recommended download: the folder is portable, `config.yaml` and the
  example workflows are included.
- `DLSS5-Enhance.exe` — the bare executable, if you already have the rest.

## What's new in 1.4.2

- **You can tell what you are picking.** The Topaz selector shows the real model
  names and what they are for — *Proteus*, *Rhea*, *Iris*, *Nyx*, *Gaia* — with a
  line underneath giving the full description, the scales it accepts and whether
  its weights are ready.
- **`--list-models` and `--fetch-models`.** The first prints the five models with
  their use and weights state; the second downloads the missing weights (that is
  what failed when a model other than Proteus was chosen).
- **All five models ship in the portable folder**: `make-portable-topaz.cmd` now
  copies every weight, not only Proteus.
- **The DLSS 5 settings are greyed out while Topaz runs the Video tab**, with a
  line explaining why. They come back when you switch to *Images*, which still
  goes through the node.

## What's new in 1.4.1

- **A ready-to-run bundle.** `make-portable-bundle.cmd` assembles a `portable\`
  folder with the program, ComfyUI (with its virtualenv and `custom_nodes`, but
  without the 12 GB of model folders) and the Topaz engine. About 10 GB; from
  that folder `--doctor` answers *Everything is ready* and nothing has to be
  installed.
- **ComfyUI on another drive is found.** The detection only looked in the user
  profile and next to the program, so an install such as `E:\Comfy\ComfyUI` was
  reported as missing.
- **A stale path no longer wins.** A `comfy.root` or `comfy.ffmpeg` left in
  `settings.json` after a move is ignored, and detection takes over — instead of
  reporting ComfyUI, the node, the runtime and ffmpeg as missing all at once.

## What's new in 1.4.0

- **A second engine: Topaz Video AI.** Pick it in the *Video* tab (or
  `--engine topaz`) and the job runs through Topaz's own ffmpeg and its
  `tvai_up` filter — **no ComfyUI, no node pack, no DLSS 5 runtime**. Models:
  `prob-4` (Proteus, the default), `rhea-1`, `iris-3`, `nyx-3`, `ghq-5`.
- **It runs from a USB stick.** `make-portable-topaz.cmd` copies Topaz Video AI
  next to the program, without the ~7 GB Python runtime of its interface: about
  **1.1 GB**, with the model descriptors, the Proteus weights and `Topaz.lic`.
  The program then prefers its own `topaz\` folder over the installed Topaz, and
  installs the portable licence on a machine that has none.
- **Presets can switch engine**, with `engine:` and `topaz_model:`.

## How the Topaz engine works

Topaz's ffmpeg has no libx264/libx265, and its hardware encoders refuse to open
when `tvai_up` is upstream of them. So a job runs in **two passes**: Topaz writes
a ProRes master, then a second ffmpeg encodes the codec you asked for. If the GPU
refuses, the tool retries with a system ffmpeg in software.

Topaz only accepts integer multipliers (Proteus: 1, 2 or 4). The tool takes the
largest one that does not exceed your target, then finishes with a lanczos step
to the exact size.

## USB stick, in two steps

1. On the machine where Topaz is installed: `make-portable-topaz.cmd`
2. Copy the whole application folder to the stick and run `DLSS5-Enhance.exe`

The DLSS 5 engine still needs ComfyUI, so on a stick it is the Topaz engine that
makes the folder self-contained.

## First run

Open **Setup…** (or run `DLSS5-Enhance.exe --cli --doctor`). It lists what is
present and what is missing:

```
[OK]      NVIDIA GPU and driver — your card, your driver
[OK]      ComfyUI — reused if found, or browse to it
[MISSING] DLSS5 node pack — installed on demand from its repository
[MISSING] DLSS5 native runtime — about 467 MB, third-party binaries
[MISSING] ffmpeg / ffprobe — ships with the node's runtime
[OK]      Free disk space
```

**Setup…** fills the gaps: it downloads ComfyUI's official Windows portable
build if you do not have it (about 1.8 GB, SHA-256 verified), installs the node
pack (no git required), and shows the DLSS 5 runtime's licence notice before
downloading it. Nothing is downloaded before you accept. It finishes with a
self test: a one-second clip is rendered to prove the whole chain works.

With the Topaz engine selected, none of that is needed: the banner is hidden and
the run only needs Topaz.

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
