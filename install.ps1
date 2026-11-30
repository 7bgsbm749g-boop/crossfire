# Link the crossfire and shipping skills into Claude Code and Codex (directory
# junctions; no admin rights needed) and add a crossfire.cmd shim. Safe to run
# again; it only replaces its own links.
$ErrorActionPreference = 'Stop'
$repo = $PSScriptRoot
$codexHome = if ($env:CODEX_HOME) { $env:CODEX_HOME } else { Join-Path $HOME '.codex' }
$binDir = if ($env:CROSSFIRE_BIN_DIR) { $env:CROSSFIRE_BIN_DIR } else { Join-Path $HOME '.local\bin' }

foreach ($skillsDir in (Join-Path $HOME '.claude\skills'), (Join-Path $codexHome 'skills')) {
    New-Item -ItemType Directory -Force -Path $skillsDir | Out-Null
    foreach ($skill in 'crossfire', 'shipping') {
        $path = Join-Path $skillsDir $skill
        if (Test-Path $path) {
            $item = Get-Item $path -Force
            if (-not $item.LinkType) { Write-Warning "skip: $path exists and is not a link"; continue }
            $item.Delete()
        }
        New-Item -ItemType Junction -Path $path -Target (Join-Path $repo "skills\$skill") | Out-Null
        Write-Output "linked $path"
    }
}

New-Item -ItemType Directory -Force -Path $binDir | Out-Null
$shim = Join-Path $binDir 'crossfire.cmd'
Set-Content -Encoding ascii -Path $shim -Value "@python `"$(Join-Path $repo 'bin\crossfire')`" %*"
Write-Output "wrote $shim"
if (-not (($env:PATH -split ';') -contains $binDir)) {
    Write-Output "note: add $binDir to PATH to run 'crossfire' directly"
}
& python (Join-Path $repo 'bin\crossfire') config --repo-dir $repo | Out-Null
if ($LASTEXITCODE -eq 0) { Write-Output 'crossfire config: ok' }
