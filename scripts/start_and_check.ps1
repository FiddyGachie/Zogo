# Thin wrapper: runs scripts/start_and_check.py with uv from the repository root.
# Usage: .\scripts\start_and_check.ps1 [--no-db] [--keep-running] [--skip-frontend]
# Does not read or set any environment variable. Exit code is the script's exit code.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    & uv run python scripts/start_and_check.py @args
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
