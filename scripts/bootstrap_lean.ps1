<#
.SYNOPSIS
    Build the verifier on Windows: elan -> Lean -> a Lake project with Mathlib.

.DESCRIPTION
    The workspace is created OUTSIDE this repository on purpose. A built
    Mathlib is several gigabytes of .olean files, and this repo may well live
    under OneDrive, which would try to sync every one of them.

    This script does not silently install elan for you — it tells you where to
    get it. Installing a toolchain is a decision, not a side effect.
#>
[CmdletBinding()]
param(
    [string]$Workspace = $env:CALCULEMUS_WORKSPACE
)

$ErrorActionPreference = "Stop"

if (-not $Workspace) {
    $base = if ($env:LOCALAPPDATA) { $env:LOCALAPPDATA } else { Join-Path $HOME "AppData\Local" }
    $Workspace = Join-Path $base "calculemus\workspace"
}
$parent = Split-Path $Workspace -Parent
$name = Split-Path $Workspace -Leaf

Write-Host "Workspace: $Workspace"

if (-not (Get-Command elan -ErrorAction SilentlyContinue)) {
    Write-Host ""
    Write-Host "elan (the Lean version manager) is not installed." -ForegroundColor Yellow
    Write-Host "Install it, open a new shell, and re-run this script:"
    Write-Host "  https://github.com/leanprover/elan#installation"
    exit 1
}

if (-not (Get-Command lake -ErrorAction SilentlyContinue)) {
    Write-Host "elan is installed but 'lake' is not on PATH. Open a new shell and retry." -ForegroundColor Yellow
    exit 1
}

if (Test-Path $Workspace) {
    Write-Host "==> Workspace already exists, skipping creation"
} else {
    Write-Host "==> Creating a Lake project with Mathlib"
    New-Item -ItemType Directory -Force $parent | Out-Null
    Push-Location $parent
    try {
        # The `math` template wires up Mathlib and pins a matching toolchain.
        & lake "+leanprover-community/mathlib4:lts" new $name math
        if ($LASTEXITCODE -ne 0) {
            Write-Host "==> LTS channel unavailable, using the default toolchain"
            & lake new $name math
            if ($LASTEXITCODE -ne 0) { throw "lake new failed" }
        }
    } finally {
        Pop-Location
    }
}

Push-Location $Workspace
try {
    Write-Host "==> Downloading prebuilt Mathlib (this is the multi-gigabyte step)"
    & lake exe cache get
    if ($LASTEXITCODE -ne 0) { throw "lake exe cache get failed" }

    Write-Host "==> Building"
    & lake build
    if ($LASTEXITCODE -ne 0) { throw "lake build failed" }
} finally {
    Pop-Location
}

Write-Host ""
Write-Host "==> Done. Checking:"
$env:CALCULEMUS_WORKSPACE = $Workspace
if (Get-Command calculemus -ErrorAction SilentlyContinue) {
    & calculemus doctor
} else {
    Write-Host "calculemus is not installed; run 'pip install -e .' then 'calculemus doctor'"
}
