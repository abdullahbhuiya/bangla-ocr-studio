<#
.SYNOPSIS
    Installs Bangla OCR Studio on a clean computer, checks everything and removes it again.
.DESCRIPTION
    Meant for Windows Sandbox (use start_sandbox.ps1) or a fresh virtual machine without internet.
    The results folder receives result.txt, the installer's log, a picture of the window, and report\report.html
    with every document that the program made.
.PARAMETER Documents
    A folder with your own scans. They are processed too, and the results are kept for you to look at.
.PARAMETER BuildServer
    For computers that cannot be clean and offline, such as GitHub's. Other programs may be installed there, and the
    firewall cuts off only this program. Needs administrator rights.
#>
param(
    [Parameter(Mandatory = $true)][string]$Setup,
    [Parameter(Mandatory = $true)][string]$Results,
    [string]$Documents = '',
    [switch]$KeepInstalled,
    [switch]$BuildServer
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'
$name = 'Bangla OCR Studio'
$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{6B0B5E53-6B2A-4E0C-9E8D-0C2B6A7D51F4}_is1'
$failed = 0
$null = New-Item -ItemType Directory -Force -Path $Results
$summary = Join-Path $Results 'result.txt'
Set-Content -Path $summary -Encoding UTF8 -Value "$name, clean computer test, $(Get-Date -Format 'yyyy-MM-dd HH:mm')"

function Write-Check([string]$What, [bool]$Passed, [string]$Detail = '') {
    if (-not $Passed) { $script:failed++ }
    $line = '{0}  {1}' -f $(if ($Passed) { 'PASS' } else { 'FAIL' }), $What
    if ($Detail) { $line += "  ($Detail)" }
    Add-Content -Path $summary -Encoding UTF8 -Value $line
    Write-Host $line
}

function Invoke-Program([string]$File, [string[]]$Arguments) {
    $process = Start-Process -FilePath $File -ArgumentList $Arguments -PassThru -Wait -WindowStyle Hidden
    return $process.ExitCode
}

# The computer itself
$windows = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion'
Add-Content -Path $summary -Encoding UTF8 -Value "$($windows.ProductName), build $($windows.CurrentBuild)"
Write-Check 'Windows is 64-bit' ([Environment]::Is64BitOperatingSystem)
if (-not $BuildServer) {
    foreach ($tool in 'python', 'py', 'tesseract', 'ocrmypdf', 'gswin64c') {
        # Windows itself has a python.exe that only opens the Store.
        $found = @(Get-Command $tool -CommandType Application -ErrorAction SilentlyContinue |
                Where-Object { $_.Source -notlike '*\WindowsApps\*' })
        Write-Check "$tool is not installed" ($found.Count -eq 0) $(if ($found.Count) { $found[0].Source } else { '' })
    }
    Write-Check 'No network' (-not [Net.NetworkInformation.NetworkInterface]::GetIsNetworkAvailable())
}

# Installation
$log = Join-Path $Results 'setup.log'
$code = Invoke-Program $Setup @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART', '/LANG=bn', "/LOG=`"$log`"")
Write-Check 'Installer finishes' ($code -eq 0) "exit code $code"
if (-not (Test-Path $key)) {
    Write-Check 'Program is in the list of installed apps' $false
    exit 1
}
$entry = Get-ItemProperty $key
$folder = $entry.InstallLocation.TrimEnd('\')
Write-Check 'Program is in the list of installed apps' $true "version $($entry.DisplayVersion)"
$window = Join-Path $folder 'BanglaOCRStudio.exe'
$worker = Join-Path $folder 'BanglaOCRWorker.exe'
$shell = New-Object -ComObject WScript.Shell
$shortcuts = 'Desktop', 'Programs' | ForEach-Object { Join-Path ([Environment]::GetFolderPath($_)) "$name.lnk" }
foreach ($shortcut in $shortcuts) {
    $right = (Test-Path $shortcut) -and ($shell.CreateShortcut($shortcut).TargetPath -eq $window)
    Write-Check "Shortcut: $shortcut" $right
}

if ($BuildServer) {
    $profiles = @(Get-NetFirewallProfile | Select-Object Name, Enabled)
    Set-NetFirewallProfile -All -Enabled True
    foreach ($program in $window, $worker, (Join-Path $folder 'components\tesseract\tesseract.exe')) {
        $null = New-NetFirewallRule -DisplayName "$name test" -Direction Outbound -Program $program -Action Block
    }
}

# The checks that the program does itself, with all four kinds of results
$report = Join-Path $Results 'report'
$code = Invoke-Program $worker @('self-test', '--report', "`"$report`"")
Write-Check 'Self-test, see report\report.html' ($code -eq 0) "exit code $code"
$facts = (Get-Content -LiteralPath (Join-Path $report 'report.json') -Raw -Encoding UTF8 | ConvertFrom-Json).environment
Write-Check 'The program worked without internet' ($facts.internet -eq 'disconnected') $facts.internet

# The window, with two documents
$samples = @(Get-ChildItem -LiteralPath $report -Recurse -File | Where-Object { @('scan.pdf', 'photo.jpg') -contains $_.Name })
$process = Start-Process -FilePath $window -ArgumentList @($samples | ForEach-Object { "`"$($_.FullName)`"" }) -PassThru
$end = (Get-Date).AddSeconds(90)
while (-not $process.HasExited -and $process.MainWindowHandle -eq 0 -and (Get-Date) -lt $end) {
    Start-Sleep -Milliseconds 500
    $process.Refresh()
}
$opened = -not $process.HasExited -and $process.MainWindowHandle -ne 0
Write-Check 'Window opens' $opened
if ($opened) {
    Start-Sleep -Seconds 10
    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    $area = [Windows.Forms.Screen]::PrimaryScreen.Bounds
    $picture = New-Object Drawing.Bitmap $area.Width, $area.Height
    $graphics = [Drawing.Graphics]::FromImage($picture)
    $graphics.CopyFromScreen($area.Location, [Drawing.Point]::Empty, $area.Size)
    $picture.Save((Join-Path $Results 'window.png'))
    $graphics.Dispose()
    $picture.Dispose()
    $null = $process.CloseMainWindow()
    Write-Check 'Window closes' ($process.WaitForExit(20000))
}

# Your own documents
if ($Documents) {
    $files = @(Get-ChildItem $Documents -File | ForEach-Object { "`"$($_.FullName)`"" })
    $code = Invoke-Program $worker (@('run') + $files + @('--output', "`"$(Join-Path $Results 'documents')`""))
    Write-Check "Your $($files.Count) documents, see the folder documents" ($code -eq 0) "exit code $code"
}

# Removal
if (-not $KeepInstalled) {
    $null = Invoke-Program (Join-Path $folder 'unins000.exe') @('/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART')
    $end = (Get-Date).AddSeconds(90)  # the uninstaller goes on in a second process
    while ((Test-Path $folder) -and (Get-Date) -lt $end) { Start-Sleep -Milliseconds 500 }
    Write-Check 'Uninstaller removes the program' (-not (Test-Path $folder))
    Write-Check 'Uninstaller removes the shortcuts' (@($shortcuts | Where-Object { Test-Path $_ }).Count -eq 0)
    Write-Check 'Uninstaller removes the entry in the list of apps' (-not (Test-Path $key))
}

if ($BuildServer) {
    Remove-NetFirewallRule -DisplayName "$name test" -ErrorAction SilentlyContinue
    foreach ($item in $profiles) { Set-NetFirewallProfile -Name $item.Name -Enabled $item.Enabled }
}
$verdict = if ($failed) { "$failed CHECKS FAILED" } else { 'ALL CHECKS PASSED' }
Add-Content -Path $summary -Encoding UTF8 -Value $verdict
Write-Host $verdict
exit [int]($failed -gt 0)
