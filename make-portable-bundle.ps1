# Assemble a ready-to-run folder: the program, ComfyUI (without its models) and
# Topaz Video AI when the portable engine was already copied.
#
#   powershell -ExecutionPolicy Bypass -File make-portable-bundle.ps1
#   powershell -ExecutionPolicy Bypass -File make-portable-bundle.ps1 -Comfy "E:\Comfy\ComfyUI"

param(
    [string]$Comfy = "",
    [string]$Destination = ""
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
if (-not $Destination) { $Destination = Join-Path $root "portable" }

function Find-Comfy {
    param([string]$Hint)
    $candidates = @()
    if ($Hint) { $candidates += $Hint }
    foreach ($drive in "C","D","E","F","G","H") {
        if (Test-Path "$drive`:\") {
            $candidates += "$drive`:\Comfy\ComfyUI"
            $candidates += "$drive`:\ComfyUI"
            $candidates += "$drive`:\ComfyUI_windows_portable"
        }
    }
    $candidates += (Join-Path $env:USERPROFILE "ComfyUI")
    foreach ($candidate in $candidates) {
        if (-not (Test-Path $candidate)) { continue }
        if ((Test-Path (Join-Path $candidate "main.py")) -or
            (Test-Path (Join-Path $candidate "ComfyUI\main.py"))) {
            return $candidate
        }
    }
    return $null
}

$comfy = Find-Comfy -Hint $Comfy
if (-not $comfy) {
    Write-Host "ComfyUI not found. Pass its folder:" -ForegroundColor Red
    Write-Host '  powershell -File make-portable-bundle.ps1 -Comfy "E:\Comfy\ComfyUI"'
    exit 1
}

$dist = Join-Path $root "dist"
if (-not (Test-Path (Join-Path $dist "DLSS5-Enhance.exe"))) {
    Write-Host "Build the executable first: build_exe.cmd" -ForegroundColor Red
    exit 1
}

Write-Host "ComfyUI : $comfy"
Write-Host "Program : $dist"
Write-Host "Output  : $Destination"
Write-Host ""

if (-not (Test-Path $Destination)) { New-Item -ItemType Directory -Path $Destination | Out-Null }

Write-Host "=== 1/3 program files ==="
robocopy $dist $Destination /E /XF *.zip /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy failed on the program files" }

Write-Host "=== 2/3 ComfyUI (models, output, input and temp excluded) ==="
$comfyDest = Join-Path $Destination "comfyui"
# Only the folders at the root of ComfyUI are excluded: a bare /XD models would
# also drop site-packages/torchvision/models and break the import chain.
$appRoots = @($comfy)
if (Test-Path (Join-Path $comfy "ComfyUI")) { $appRoots += (Join-Path $comfy "ComfyUI") }
$excluded = foreach ($base in $appRoots) {
    foreach ($name in "models", "output", "input", "temp", "user") {
        $path = Join-Path $base $name
        if (Test-Path $path) { $path }
    }
}
robocopy $comfy $comfyDest /E /MT:16 /XD @excluded "$comfy\__pycache__" "$comfy\.git" /XF *.log /NFL /NDL /NJH /NJS /NP | Out-Null
if ($LASTEXITCODE -ge 8) { throw "robocopy failed on ComfyUI" }

Write-Host "=== 3/4 Topaz engine (when already copied) ==="
$topaz = Join-Path $root "topaz"
$topazDest = Join-Path $Destination "topaz"
if (Test-Path (Join-Path $topaz "ffmpeg.exe")) {
    robocopy $topaz $topazDest /E /MT:16 /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "robocopy failed on the Topaz engine" }
} else {
    Write-Host "  no topaz\ folder: the bundle will use the installed Topaz, if any."
}

Write-Host "=== 4/4 software ffmpeg (machines without NVENC) ==="
# The Topaz ffmpeg has no libx264/libx265: without this one, an AMD or Intel
# machine can only encode ProRes. This is what makes the bundle usable there.
$ffmpegBin = Join-Path $Destination "ffmpeg\bin"
$ffmpegSrc = (Get-Command ffmpeg -ErrorAction SilentlyContinue).Source
if ($ffmpegSrc) {
    New-Item -ItemType Directory -Force -Path $ffmpegBin | Out-Null
    Copy-Item $ffmpegSrc (Join-Path $ffmpegBin "ffmpeg.exe") -Force
    $probeSrc = Join-Path (Split-Path $ffmpegSrc -Parent) "ffprobe.exe"
    if (Test-Path $probeSrc) {
        Copy-Item $probeSrc (Join-Path $ffmpegBin "ffprobe.exe") -Force
    }
    @(
        "This ffmpeg is used for software encoding when the GPU has no NVENC.",
        "It comes from the machine that built this bundle; ffmpeg is licensed",
        "under the GPL/LGPL (see https://ffmpeg.org/legal.html).",
        "Source build: https://www.gyan.dev/ffmpeg/builds/"
    ) | Set-Content -Encoding UTF8 (Join-Path $Destination "ffmpeg\README.txt")
    Write-Host "  copied $ffmpegSrc"
} else {
    Write-Host "  no ffmpeg on the PATH: AMD/Intel machines will only encode ProRes."
}

$size = (Get-ChildItem $Destination -Recurse -File -ErrorAction SilentlyContinue |
    Measure-Object Length -Sum).Sum
Write-Host ""
Write-Host ("=== Done: {0} ({1:N1} GB) ===" -f $Destination, ($size / 1GB)) -ForegroundColor Green
Write-Host "Run DLSS5-Enhance.exe from that folder, or copy it to a USB stick."
Write-Host "ComfyUI is found automatically in comfyui\ and Topaz in topaz\."
exit 0
