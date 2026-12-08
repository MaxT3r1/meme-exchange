# One command to run everything: server, tunnel and auto-recovery.
# Run:  powershell -ExecutionPolicy Bypass -File .\start.ps1
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

function Stop-FromPidFile($file) {
    if (Test-Path $file) {
        $raw = (Get-Content $file -Raw).Trim()
        if ($raw) { Stop-Process -Id ([int]$raw) -Force -ErrorAction SilentlyContinue }
        Remove-Item $file -Force -ErrorAction SilentlyContinue
    }
}

Stop-FromPidFile (Join-Path $root 'server.pid')
Stop-FromPidFile (Join-Path $root 'tunnel.pid')
Stop-FromPidFile (Join-Path $root 'cf.pid')

$python = Join-Path $root '.venv\Scripts\python.exe'
Write-Host 'Starting server + tunnel + watchdog. Press Ctrl+C to stop.'
& $python (Join-Path $root 'watch.py')
