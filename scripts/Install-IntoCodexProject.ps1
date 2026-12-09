param(
    [Parameter(Mandatory = $true)]
    [string]$TargetPath
)

$ErrorActionPreference = 'Stop'
$source = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
$target = [System.IO.Path]::GetFullPath($TargetPath)
if (-not (Test-Path -LiteralPath $target)) {
    New-Item -ItemType Directory -Path $target -Force | Out-Null
}

$sourceFiles = Get-ChildItem -LiteralPath $source -Recurse -File -Force | Where-Object {
    $_.FullName -notmatch '[\\/](demo-output|__pycache__|\.venv|\.git|.*egg-info)[\\/]'
}
$copied = 0
$skipped = 0
foreach ($file in $sourceFiles) {
    $relative = $file.FullName.Substring($source.Length) -replace '^[\\/]+', ''
    # Keep the existing Codex AGENTS.md intact; merge deliberately after import.
    if ($relative -eq 'AGENTS.md' -and (Test-Path -LiteralPath (Join-Path $target 'AGENTS.md'))) {
        $destination = Join-Path $target 'AGENTS.career-agent.suggested.md'
    } else {
        $destination = Join-Path $target $relative
    }
    if (Test-Path -LiteralPath $destination) {
        Write-Host "SKIP (exists): $relative"
        $skipped += 1
        continue
    }
    $directory = Split-Path -Parent $destination
    New-Item -ItemType Directory -Path $directory -Force | Out-Null
    Copy-Item -LiteralPath $file.FullName -Destination $destination
    Write-Host "COPY: $relative"
    $copied += 1
}
Write-Host "Imported $copied files, skipped $skipped existing files into: $target"
Write-Host 'Open the target folder in Codex and start a fresh session.'
Write-Host 'If AGENTS.career-agent.suggested.md was created, merge its contents into the existing AGENTS.md manually.'
