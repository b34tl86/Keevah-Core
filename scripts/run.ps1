# Start the Keevah backend (FastAPI) and telephony service on Windows (development).
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

if (-not (Test-Path ".env")) { throw "Missing .env - copy .env.example to .env and fill it in." }
$py = Join-Path (Get-Location) ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "Missing .venv - see README 'Quick start'." }

# Build the React dashboard into frontend\dist when it's missing or older than its sources.
# Node.js is needed for this step only, never at runtime. $env:SKIP_FRONTEND_BUILD = "1" skips it.
if ($env:SKIP_FRONTEND_BUILD -ne "1") {
    $built = "frontend\dist\index.html"
    $stale = -not (Test-Path $built)
    if (-not $stale) {
        $builtAt = (Get-Item $built).LastWriteTime
        $sources = @("frontend\src", "frontend\public", "frontend\index.html", "frontend\package-lock.json", "frontend\vite.config.ts")
        $stale = [bool](Get-ChildItem $sources -Recurse -File | Where-Object { $_.LastWriteTime -gt $builtAt } | Select-Object -First 1)
    }
    if ($stale) {
        if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
            throw "Node.js 20.19+ (npm) is needed to build the dashboard. Install it, or set SKIP_FRONTEND_BUILD=1 with a prebuilt frontend\dist."
        }
        Write-Host "Building the dashboard (frontend\dist)..."
        Push-Location frontend
        try {
            npm ci --no-audit --no-fund
            if ($LASTEXITCODE -ne 0) { throw "npm ci failed." }
            npm run build
            if ($LASTEXITCODE -ne 0) { throw "Dashboard build failed." }
        }
        finally { Pop-Location }
    }
}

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
