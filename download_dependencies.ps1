<#
.SYNOPSIS
    Downloads everything a build needs into vendor\downloads.

.DESCRIPTION
    Reads vendor-lock.json, which names the official address, size and SHA-256
    checksum of every file. A file that is already there and correct is kept.
    A file that does not match its checksum is deleted and the script stops, so
    nothing unexpected can ever get into a build.

.PARAMETER Check
    Only check the files that are already there. Nothing is downloaded.

.EXAMPLE
    .\download_dependencies.ps1
#>
[CmdletBinding()]
param([switch]$Check)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # the progress bar slows Windows PowerShell down a lot
[Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

$folder = Join-Path (Join-Path $PSScriptRoot 'vendor') 'downloads'
$lock = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'vendor-lock.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if (-not (Test-Path -LiteralPath $folder)) { New-Item -ItemType Directory -Path $folder | Out-Null }

function Test-VendorFile([string]$Path, $Entry) {
    if (-not (Test-Path -LiteralPath $Path)) { return $false }
    if ((Get-Item -LiteralPath $Path).Length -ne $Entry.size) { return $false }
    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash -eq $Entry.sha256
}

function Test-Busy($Problem) {
    # The server answered, but cannot help at the moment. That passes, unlike a missing connection.
    $response = $Problem.Exception.PSObject.Properties['Response']
    if (-not $response -or -not $response.Value) { return $false }
    $status = [int]$response.Value.StatusCode
    return $status -ge 500 -or $status -eq 429
}

$bad = @()
$fetched = 0
foreach ($entry in $lock.files) {
    $target = Join-Path $folder $entry.file
    if (Test-VendorFile $target $entry) { continue }
    if ($Check) { $bad += $entry.file; continue }
    if (-not $entry.url.StartsWith('https://')) { throw "$($entry.file): only HTTPS addresses are allowed." }

    $partial = "$target.part"
    $done = $false
    $attempts = 3
    for ($attempt = 1; $attempt -le $attempts -and -not $done; $attempt++) {
        Write-Host ("Downloading {0} ({1:N1} MB)" -f $entry.file, ($entry.size / 1MB))
        try {
            Invoke-WebRequest -Uri $entry.url -OutFile $partial -UseBasicParsing
            $done = $true
        } catch {
            if (Test-Busy $_) { $attempts = 9 }
            Write-Warning "Attempt $attempt of $attempts failed: $($_.Exception.Message)"
            if ($attempt -lt $attempts) { Start-Sleep -Seconds ([Math]::Min(60, 3 * [Math]::Pow(2, $attempt - 1))) }
        }
    }
    if (-not $done) { throw "Could not download $($entry.url). Check the internet connection and run this script again." }
    if (-not (Test-VendorFile $partial $entry)) {
        $actual = (Get-FileHash -LiteralPath $partial -Algorithm SHA256).Hash
        Remove-Item -LiteralPath $partial
        throw "$($entry.file) does not match its checksum and was deleted. Expected $($entry.sha256), got $actual."
    }
    Move-Item -LiteralPath $partial -Destination $target -Force
    $fetched++
}

if ($bad.Count -gt 0) { throw "Missing or changed files: $($bad -join ', '). Run .\download_dependencies.ps1" }
Write-Host ("{0} files are in vendor\downloads and match vendor-lock.json. {1} were downloaded now." -f $lock.files.Count, $fetched)
