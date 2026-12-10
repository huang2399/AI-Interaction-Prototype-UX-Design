<#
.SYNOPSIS
    List (or safely remove) temporary/debug artifacts in the imu_web_demo project.

.DESCRIPTION
    By default this script ONLY lists what would be cleaned (read-only preview).
    Use -Delete to actually move the listed files/folders to the Windows Recycle Bin.

    Usage:
        powershell -ExecutionPolicy Bypass -File .\cleanup_temp.ps1            # preview
        powershell -ExecutionPolicy Bypass -File .\cleanup_temp.ps1 -Delete     # to Recycle Bin
#>
param(
    [switch]$Delete
)

$ErrorActionPreference = 'SilentlyContinue'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path

# Root-level temporary file patterns
$rootFilePatterns = @(
    'stdout*.txt', 'out*.txt', 'err*.txt', '3tap_*.txt',
    'srv_verify.txt', 'boot_log.txt', 'flash_exit.txt', 'export_log2.txt',
    '_*.txt', '*_out.txt', '*_err.txt', '*.log'
)

# server/ temporary file patterns
$serverFilePatterns = @(
    'flask*.txt', 'server_*.txt', 'server_*.log', '*.log', '*.bak'
)

# Directory patterns (test sandboxes / bytecode caches)
$dirPatterns = @('_week*_sandbox', '__pycache__')

$files = @()
foreach ($p in $rootFilePatterns) {
    $files += Get-ChildItem -Path $root -Filter $p -File
}
$serverDir = Join-Path $root 'server'
if (Test-Path $serverDir) {
    foreach ($p in $serverFilePatterns) {
        $files += Get-ChildItem -Path $serverDir -Filter $p -File
    }
}
$dirs = @()
foreach ($p in $dirPatterns) {
    $dirs += Get-ChildItem -Path $root -Directory -Filter $p
}
$dirs += Get-ChildItem -Path $serverDir -Directory -Filter '__pycache__'

# De-duplicate, but KEEP operation.log (it is the Week16 report data source)
$files = $files | Where-Object { $_.Name -ne 'operation.log' } | Sort-Object FullName -Unique
$dirs  = $dirs  | Sort-Object FullName -Unique

Write-Host "============================================================"
Write-Host " Project cleanup"
Write-Host " Root: $root"
Write-Host " Mode: $(if ($Delete) { 'DELETE -> Recycle Bin' } else { 'PREVIEW (no changes)' })"
Write-Host "============================================================"
Write-Host ""
Write-Host "Files to clean: $($files.Count)"
foreach ($f in $files) {
    $rel = $f.FullName.Substring($root.Length + 1)
    Write-Host ("  {0,10} B  {1}" -f $f.Length, $rel)
}
Write-Host ""
Write-Host "Directories to clean: $($dirs.Count)"
foreach ($d in $dirs) {
    $rel = $d.FullName.Substring($root.Length + 1)
    Write-Host "  DIR  $rel"
}
Write-Host ""
Write-Host "NOTE: build/, managed_components/, photos/ and server/photos/"
Write-Host "      are intentionally NOT touched (firmware binaries / real data)."
Write-Host "============================================================"

if (-not $Delete) {
    Write-Host "Preview only. Re-run with -Delete to move items to Recycle Bin."
    exit 0
}

Add-Type -AssemblyName Microsoft.VisualBasic
$moved = 0
foreach ($f in $files) {
    try {
        [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteFile(
            $f.FullName,
            [Microsoft.VisualBasic.FileIO.UIOption]::OnlyErrorDialogs,
            [Microsoft.VisualBasic.FileIO.RecycleOption]::SendToRecycleBin)
        $moved++
    } catch {
        Write-Warning "Failed: $($f.FullName) -> $($_.Exception.Message)"
    }
}
foreach ($d in $dirs) {
    try {
        [Microsoft.VisualBasic.FileIO.FileSystem]::DeleteDirectory(
            $d.FullName,
            [Microsoft.VisualBasic.FileIO.UIOption]::OnlyErrorDialogs,
            [Microsoft.VisualBasic.FileIO.RecycleOption]::SendToRecycleBin)
        $moved++
    } catch {
        Write-Warning "Failed: $($d.FullName) -> $($_.Exception.Message)"
    }
}
Write-Host "Moved $moved item(s) to Recycle Bin."
