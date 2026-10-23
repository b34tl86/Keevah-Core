# Start the NextGen Receptionist backend (FastAPI) and telephony service on Windows (development).
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

if (-not (Test-Path ".env")) { throw "Missing .env - copy .env.example to .env and fill it in." }
$py = Join-Path (Get-Location) ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "Missing .venv - see README 'Quick start'." }

& $py -m scripts.seed_db
if ($LASTEXITCODE -ne 0) { throw "Database seed failed." }

$backend = Start-Process $py -PassThru -NoNewWindow -ArgumentList @(
    "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", "8000", "--workers", "1",
    "--proxy-headers", "--forwarded-allow-ips=127.0.0.1")
$telephony = Start-Process $py -PassThru -NoNewWindow -ArgumentList @("-m", "telephony.server")

Write-Host "Backend   PID $($backend.Id) -> http://127.0.0.1:8000"
Write-Host "Telephony PID $($telephony.Id) -> FastAGI 127.0.0.1:4573, AudioSocket 127.0.0.1:9092"
Write-Host "Press Ctrl+C to stop."
try {
    while (-not $backend.HasExited -and -not $telephony.HasExited) { Start-Sleep -Seconds 1 }
    Write-Warning "A service exited; stopping the other."
}
finally {
    foreach ($p in @($backend, $telephony)) {
        if (-not $p.HasExited) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
    }
}
