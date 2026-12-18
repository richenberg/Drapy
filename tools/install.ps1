<#
    Copies drapy/ into Blender's addons folder, replacing what is there.

        powershell -ExecutionPolicy Bypass -File tools\install.ps1
        powershell -ExecutionPolicy Bypass -File tools\install.ps1 -BlenderVersion 4.2

    Blender reads the addon from the addons folder, never from this repo, so
    editing the source and reloading inside Blender will keep running the old
    code until you run this. After it finishes, restart Blender or hit F3 and
    pick Reload Scripts.
#>
param(
    [string]$BlenderVersion = "5.1"
)

$ErrorActionPreference = "Stop"

$root   = Split-Path -Parent $PSScriptRoot
$source = Join-Path $root "drapy"
$addons = Join-Path $env:APPDATA "Blender Foundation\Blender\$BlenderVersion\scripts\addons"
$target = Join-Path $addons "drapy"

if (-not (Test-Path -LiteralPath $source)) {
    throw "No drapy/ folder next to tools/. Run this from inside the repo."
}
if (-not (Test-Path -LiteralPath $addons)) {
    New-Item -ItemType Directory -Path $addons -Force | Out-Null
    Write-Host "created $addons"
}

if (Test-Path -LiteralPath $target) {
    Remove-Item -LiteralPath $target -Recurse -Force
}
Copy-Item -LiteralPath $source -Destination $target -Recurse

# Stale bytecode survives a copy and Blender will happily serve it.
Get-ChildItem -LiteralPath $target -Recurse -Directory -Filter "__pycache__" |
    ForEach-Object { Remove-Item -LiteralPath $_.FullName -Recurse -Force }

$count = (Get-ChildItem -LiteralPath $target -Recurse -File -Filter "*.py").Count
Write-Host "installed $count python files to $target"
Write-Host "now restart Blender, or press F3 and run Reload Scripts."
