param(
    [Parameter(Mandatory = $true)]
    [string]$ProjectRoot,
    [switch]$SkipValidation
)

$ErrorActionPreference = 'Stop'
$SourceRoot = (Resolve-Path $PSScriptRoot).Path
$ProjectRoot = [System.IO.Path]::GetFullPath($ProjectRoot)

if (-not (Test-Path -LiteralPath $ProjectRoot -PathType Container)) {
    throw "ProjectRoot does not exist: $ProjectRoot"
}

$timestamp = Get-Date -Format 'yyyyMMdd_HHmmss_fff'
$backupRoot = Join-Path $ProjectRoot (Join-Path '_backups' "smof_recovery_$timestamp")
New-Item -ItemType Directory -Force -Path $backupRoot | Out-Null

$excludedParts = @('__pycache__', '.venv', 'venv', 'logs', 'runs', '_backups', '.git')
$sourceFiles = Get-ChildItem -LiteralPath $SourceRoot -Recurse -File | Where-Object {
    $relative = $_.FullName.Substring($SourceRoot.Length).TrimStart([System.IO.Path]::DirectorySeparatorChar)
    $parts = $relative -split '[\\/]'
    $excluded = $false
    foreach ($part in $parts) {
        if ($excludedParts -contains $part) { $excluded = $true; break }
    }
    -not $excluded -and $_.Extension -ne '.pyc'
}

$changedFiles = New-Object System.Collections.Generic.List[object]
$testsBackup = $null
$testsTarget = Join-Path $ProjectRoot 'tests'
$testsSource = Join-Path $SourceRoot 'tests'

try {
    # Replace the test suite as a unit so obsolete tests from prior project
    # versions cannot be mistaken for the current recovery architecture.
    if (Test-Path -LiteralPath $testsTarget) {
        $testsBackup = Join-Path $backupRoot 'tests'
        Copy-Item -LiteralPath $testsTarget -Destination $testsBackup -Recurse -Force
        Remove-Item -LiteralPath $testsTarget -Recurse -Force
    }

    foreach ($sourceFile in $sourceFiles) {
        $relative = $sourceFile.FullName.Substring($SourceRoot.Length).TrimStart([System.IO.Path]::DirectorySeparatorChar)
        $destination = Join-Path $ProjectRoot $relative
        $destinationDirectory = Split-Path -Parent $destination
        New-Item -ItemType Directory -Force -Path $destinationDirectory | Out-Null

        $backupPath = $null
        if (Test-Path -LiteralPath $destination -PathType Leaf) {
            $backupPath = Join-Path $backupRoot $relative
            $backupDirectory = Split-Path -Parent $backupPath
            New-Item -ItemType Directory -Force -Path $backupDirectory | Out-Null
            Copy-Item -LiteralPath $destination -Destination $backupPath -Force
        }

        Copy-Item -LiteralPath $sourceFile.FullName -Destination $destination -Force
        $changedFiles.Add([pscustomobject]@{
            Destination = $destination
            Backup = $backupPath
        })
    }

    if (-not $SkipValidation) {
        $python = Get-Command python -ErrorAction Stop
        $pythonFiles = @($sourceFiles | Where-Object { $_.Extension -eq '.py' } | ForEach-Object {
            $relative = $_.FullName.Substring($SourceRoot.Length).TrimStart([System.IO.Path]::DirectorySeparatorChar)
            Join-Path $ProjectRoot $relative
        })

        Push-Location $ProjectRoot
        try {
            if ($pythonFiles.Count -gt 0) {
                $compileArgs = @('-m', 'py_compile') + $pythonFiles
                & $python.Source @compileArgs
                if ($LASTEXITCODE -ne 0) { throw 'Python syntax validation failed.' }
            }

            & $python.Source -m unittest discover -s (Join-Path $ProjectRoot 'tests') -v
            if ($LASTEXITCODE -ne 0) { throw 'Unit tests failed.' }
        }
        finally {
            Pop-Location
        }
    }

    Write-Host ''
    Write-Host 'SMOF Recovery-First files installed successfully.' -ForegroundColor Green
    Write-Host "Backup: $backupRoot"
    Write-Host 'Next: start model_server.py, then main.py in a second terminal.'
}
catch {
    Write-Warning "Installation/validation failed: $($_.Exception.Message)"
    Write-Warning 'Rolling back files modified by this installer...'

    $rollbackItems = $changedFiles.ToArray()
    [array]::Reverse($rollbackItems)
    foreach ($item in $rollbackItems) {
        if ($item.Backup -and (Test-Path -LiteralPath $item.Backup -PathType Leaf)) {
            $parent = Split-Path -Parent $item.Destination
            New-Item -ItemType Directory -Force -Path $parent | Out-Null
            Copy-Item -LiteralPath $item.Backup -Destination $item.Destination -Force
        }
        elseif (Test-Path -LiteralPath $item.Destination -PathType Leaf) {
            Remove-Item -LiteralPath $item.Destination -Force
        }
    }

    if ($testsBackup -and (Test-Path -LiteralPath $testsBackup)) {
        if (Test-Path -LiteralPath $testsTarget) {
            Remove-Item -LiteralPath $testsTarget -Recurse -Force
        }
        Copy-Item -LiteralPath $testsBackup -Destination $testsTarget -Recurse -Force
    }

    throw
}
