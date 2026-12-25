<#
.SYNOPSIS
    Tests the installer in Windows Sandbox: a new, empty Windows without network that disappears when it is closed.
.DESCRIPTION
    Needs Windows 10 or 11 Pro, Enterprise or Education with the feature "Windows Sandbox" turned on.
    The results are in the folder clean_machine_results next to the installer.
#>
param(
    [string]$Setup = (Join-Path $PSScriptRoot '..\..\dist\BanglaOCRStudio_Setup_x64.exe'),
    [string]$Documents = ''
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
$sandbox = Join-Path $env:SystemRoot 'System32\WindowsSandbox.exe'
if (-not (Test-Path $sandbox)) {
    throw 'Windows Sandbox is not turned on. Open "Turn Windows features on or off", tick "Windows Sandbox" and restart. Windows Home does not have it.'
}
$Setup = (Resolve-Path $Setup).Path
$results = Join-Path (Split-Path $Setup) 'clean_machine_results'
$null = New-Item -ItemType Directory -Force -Path $results
$command = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -NoExit -File C:\kit\check.ps1'
$command += " -Setup `"C:\setup\$(Split-Path $Setup -Leaf)`" -Results C:\results"
$folders = [ordered]@{ 'C:\kit' = $PSScriptRoot; 'C:\setup' = (Split-Path $Setup); 'C:\results' = $results }
if ($Documents) {
    $folders['C:\documents'] = (Resolve-Path $Documents).Path
    $command += ' -Documents C:\documents'
}
$mapped = foreach ($inside in $folders.Keys) {
    $locked = ($inside -ne 'C:\results').ToString().ToLower()
    $outside = [Security.SecurityElement]::Escape($folders[$inside])
    "<MappedFolder><HostFolder>$outside</HostFolder><SandboxFolder>$inside</SandboxFolder><ReadOnly>$locked</ReadOnly></MappedFolder>"
}
$settings = @"
<Configuration>
  <Networking>Disable</Networking>
  <MappedFolders>
    $($mapped -join "`r`n    ")
  </MappedFolders>
  <LogonCommand><Command>$([Security.SecurityElement]::Escape($command))</Command></LogonCommand>
</Configuration>
"@
$file = Join-Path $results 'clean_machine.wsb'
Set-Content -Path $file -Value $settings -Encoding UTF8
Write-Host "Starting Windows Sandbox. Results will appear in $results"
Start-Process -FilePath $sandbox -ArgumentList "`"$file`""
