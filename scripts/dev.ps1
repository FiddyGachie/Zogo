# Thin wrapper for scripts/dev.py (setup, migrate, seed, start, check, stop).
# Usage: .\scripts\dev.ps1 <command> [options]      e.g. .\scripts\dev.ps1 start
# Does not read or set any environment variable. Exit code is the script's exit code.
# If PowerShell blocks this file: powershell -ExecutionPolicy Bypass -File scripts\dev.ps1 <command>
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    if ($args.Count -gt 0 -and $args[0] -eq "setup") {
        # `uv sync` replaces the project environment, so setup runs outside it.
        & uv run --no-project python scripts/dev.py @args
    }
    else {
        & uv run python scripts/dev.py @args
    }
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
