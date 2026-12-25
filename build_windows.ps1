<#
.SYNOPSIS
    Builds the program, the portable folder and BanglaOCRStudio_Setup_x64.exe.

.DESCRIPTION
    Needs 64-bit Windows 10 or 11 and nothing else. Python, Tesseract, Inno
    Setup and all libraries come from vendor\downloads. A Python that is
    installed on this computer and the PATH are not used.

    Results are written to dist\, logs to build\.

.PARAMETER SkipDownload
    Do not look for missing downloads. For building without the internet.

.PARAMETER SkipTests
    Do not run the automated tests. The packaged program still checks itself.

.PARAMETER Clean
    Delete the build folder first, including the build's own Python.

.EXAMPLE
    .\build_windows.ps1
#>
[CmdletBinding()]
param([switch]$SkipDownload, [switch]$SkipTests, [switch]$Clean)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
if (-not [Environment]::Is64BitOperatingSystem) { throw 'A 64-bit Windows is needed.' }

$build = Join-Path $PSScriptRoot 'build'
$downloads = Join-Path $PSScriptRoot 'vendor\downloads'
$python = Join-Path $build 'python\python.exe'
$venvPython = Join-Path $build 'venv\Scripts\python.exe'
$program = Join-Path $PSScriptRoot 'dist\BanglaOCRStudio'

function Invoke-Step([string]$Name, [string]$Command, [string[]]$Arguments) {
    Write-Host ''
    Write-Host "== $Name" -ForegroundColor Cyan
    & $Command @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Name failed with code $LASTEXITCODE. Details are in build\build.log." }
}

# Nothing from this computer's own Python may leak into the build.
$saved = @{}
$isolated = @{
    PATH = "$env:SystemRoot\System32;$env:SystemRoot;$env:SystemRoot\System32\WindowsPowerShell\v1.0"
    PYTHONPATH = $null; PYTHONHOME = $null; PYTHONNOUSERSITE = '1'; PYTHONUTF8 = '1'; PYTHONDONTWRITEBYTECODE = '1'
    PIP_CONFIG_FILE = 'nul'; PIP_NO_INDEX = '1'; TESSDATA_PREFIX = $null; BOS_APP_DIR = $null
}
foreach ($name in $isolated.Keys) {
    $saved[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
    [Environment]::SetEnvironmentVariable($name, $isolated[$name], 'Process')
}
try {
    if ($Clean -and (Test-Path -LiteralPath $build)) { Remove-Item -LiteralPath $build -Recurse -Force }
    if (-not (Test-Path -LiteralPath $build)) { New-Item -ItemType Directory -Path $build | Out-Null }

    if ($SkipDownload) { & (Join-Path $PSScriptRoot 'download_dependencies.ps1') -Check }
    else { & (Join-Path $PSScriptRoot 'download_dependencies.ps1') }

    if (-not (Test-Path -LiteralPath $python)) {
        $archive = Get-ChildItem -LiteralPath $downloads -Filter 'cpython-3.12*.tar.gz' | Select-Object -First 1
        Invoke-Step 'Unpacking Python' "$env:SystemRoot\System32\tar.exe" @('-xzf', $archive.FullName, '-C', $build)
    }
    if (-not (Test-Path -LiteralPath $venvPython)) {
        Invoke-Step 'Creating the build environment' $python @('-m', 'venv', (Join-Path $build 'venv'))
        Invoke-Step 'Installing pinned packages' $venvPython @('-m', 'pip', 'install', '--disable-pip-version-check',
            '--no-deps', '--no-index', '--find-links', $downloads, '--require-hashes', '-r', 'requirements.lock')
    }

    Invoke-Step 'Building the program' $venvPython @('scripts\build.py', 'vendor', 'stage', 'freeze', 'assemble', 'audit')
    Invoke-Step 'Checking the packaged program' (Join-Path $program 'BanglaOCRWorker.exe') @('self-test', '--report', (Join-Path $build 'self-test'))
    if (-not $SkipTests) {
        $env:BOS_APP_DIR = $program
        Invoke-Step 'Running the automated tests' $venvPython @('-m', 'pytest', 'tests', '-q', "--junitxml=$(Join-Path $build 'tests.xml')")
        $env:BOS_APP_DIR = $null
    }
    Invoke-Step 'Creating the installer and the portable folder' $venvPython @('scripts\build.py', 'installer', 'portable', 'report')
} finally {
    foreach ($name in $saved.Keys) { [Environment]::SetEnvironmentVariable($name, $saved[$name], 'Process') }
}

Write-Host ''
Get-ChildItem -LiteralPath (Join-Path $PSScriptRoot 'dist') -File | ForEach-Object { Write-Host ("{0}  {1:N1} MB" -f $_.Name, ($_.Length / 1MB)) }
