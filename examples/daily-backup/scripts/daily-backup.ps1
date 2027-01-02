<#
.SYNOPSIS
Back up files changed recently from a source folder into a timestamped folder.

.DESCRIPTION
Default source: the current user's Documents folder.
Default destination: %USERPROFILE%\RetraceBackups
Writes backup-report.txt in the current working directory so Retrace can record
it as a step output. Uses only built-in Windows PowerShell features.

.PARAMETER Source
Folder to back up. Defaults to the Windows Documents folder.

.PARAMETER Dest
Root backup folder. Each run creates a yyyyMMdd-HHmmss subfolder inside it.

.PARAMETER Days
Only copy files modified in the last N days (24-hour windows). Default: 1.

.PARAMETER MaxFileMB
Skip files larger than this size in MB. Default: 200.

.PARAMETER DryRun
List what would be copied without copying anything.
#>
[CmdletBinding()]
param(
    [string]$Source = [Environment]::GetFolderPath('MyDocuments'),
    [string]$Dest = (Join-Path $env:USERPROFILE 'RetraceBackups'),
    [int]$Days = 1,
    [int]$MaxFileMB = 200,
    [switch]$DryRun
)

$ErrorActionPreference = 'Stop'

if ([string]::IsNullOrWhiteSpace($Source)) {
    throw 'Source folder is empty. Pass -Source "C:\path\to\folder".'
}
if ([string]::IsNullOrWhiteSpace($Dest)) {
    throw 'Destination folder is empty. Pass -Dest "C:\path\to\backups".'
}
if ($Days -lt 1) {
    throw 'Days must be 1 or greater.'
}
if ($MaxFileMB -lt 1) {
    throw 'MaxFileMB must be 1 or greater.'
}
if (-not (Test-Path -LiteralPath $Source -PathType Container)) {
    throw "Source folder not found: $Source"
}

$reportPath = Join-Path (Get-Location).Path 'backup-report.txt'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$since = (Get-Date).AddDays(-$Days)
$sourceFull = (Resolve-Path -LiteralPath $Source).Path.TrimEnd('\')
$backupDir = Join-Path $Dest $stamp
$maxBytes = [int64]$MaxFileMB * 1MB

$lines = New-Object System.Collections.Generic.List[string]
$lines.Add('Retrace daily backup report')
$lines.Add('Time: ' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'))
$lines.Add('Source: ' + $sourceFull)
$lines.Add('Destination: ' + $backupDir)
$lines.Add('Changed within hours: ' + ($Days * 24))
$lines.Add('Max file size MB: ' + $MaxFileMB)

$copied = 0
$skippedLarge = 0
$failed = 0
$totalBytes = [int64]0

try {
    $files = Get-ChildItem -LiteralPath $sourceFull -File -Recurse -ErrorAction SilentlyContinue |
        Where-Object {
            $_.LastWriteTime -ge $since -and
            -not ($_.Attributes -band [System.IO.FileAttributes]::ReparsePoint)
        }

    foreach ($file in $files) {
        $relative = $file.FullName.Substring($sourceFull.Length).TrimStart('\')
        if ($file.Length -gt $maxBytes) {
            $skippedLarge++
            $lines.Add('SKIP (too large): ' + $relative)
            continue
        }
        if ($DryRun) {
            $copied++
            $totalBytes += $file.Length
            $lines.Add('WOULD COPY: ' + $relative)
            continue
        }
        $target = Join-Path $backupDir $relative
        try {
            $parent = Split-Path -Parent $target
            if (-not (Test-Path -LiteralPath $parent)) {
                New-Item -ItemType Directory -Path $parent -Force | Out-Null
            }
            Copy-Item -LiteralPath $file.FullName -Destination $target -Force
            $copied++
            $totalBytes += $file.Length
        } catch {
            $failed++
            $lines.Add('FAILED: ' + $relative + ' -> ' + $_.Exception.Message)
        }
    }
} catch {
    $failed++
    $lines.Add('ERROR: ' + $_.Exception.Message)
}

if ($DryRun) {
    $lines.Add('Mode: dry run (no files copied)')
}
$lines.Add('Copied files: ' + $copied)
$lines.Add('Skipped large files: ' + $skippedLarge)
$lines.Add('Failed files: ' + $failed)
$lines.Add('Total MB: ' + [math]::Round($totalBytes / 1MB, 2))

$lines | Set-Content -LiteralPath $reportPath -Encoding UTF8
$lines | ForEach-Object { Write-Output $_ }

if ($failed -gt 0) {
    throw "Backup finished with $failed failure(s). See backup-report.txt."
}
