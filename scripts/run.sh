#!/usr/bin/env bash
# Start the Keevah backend (FastAPI) and telephony service (FastAGI + AudioSocket).
set -euo pipefail
cd "$(dirname "$0")/.."

[ -f .env ] || { echo "Missing .env - copy .env.example to .env and fill it in." >&2; exit 1; }
PY=.venv/bin/python
[ -x "$PY" ] || { echo "Missing .venv - see README 'Quick start'." >&2; exit 1; }

# Build the React dashboard into frontend/dist when it's missing or older than its sources.
# Node.js is needed for this step only, never at runtime. SKIP_FRONTEND_BUILD=1 skips it
# (frontend development with `npm run dev`, or a server that ships a prebuilt frontend/dist).
build_frontend() {
    local built=frontend/dist/index.html
    [ "${SKIP_FRONTEND_BUILD:-0}" = 1 ] && return
    if [ -f "$built" ] && [ -z "$(find frontend/src frontend/public frontend/index.html \
            frontend/package-lock.json frontend/vite.config.ts -newer "$built" -print -quit 2>/dev/null)" ]; then
        return
    fi
    command -v npm >/dev/null || {
        echo "Node.js 20.19+ (npm) is needed to build the dashboard. Install it, or set SKIP_FRONTEND_BUILD=1 with a prebuilt frontend/dist." >&2
        exit 1
    }
    echo "Building the dashboard (frontend/dist)..."
    (cd frontend && npm ci --no-audit --no-fund && npm run build)
}
build_frontend

"$PY" -m scripts.seed_db

# One worker: the live-call registry that feeds the dashboard lives in process memory.
# --proxy-headers lets /internal/* recognise requests that came through the reverse proxy.
"$PY" -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --workers 1 \
    --proxy-headers --forwarded-allow-ips=127.0.0.1 &
BACKEND=$!
"$PY" -m telephony.server &
TELEPHONY=$!

stop() { kill "$BACKEND" "$TELEPHONY" 2>/dev/null || true; wait || true; }
trap stop INT TERM EXIT

echo "Backend   PID $BACKEND  -> http://127.0.0.1:8000"
echo "Telephony PID $TELEPHONY -> FastAGI 127.0.0.1:4573, AudioSocket 127.0.0.1:9092"
# Stop both when either exits. A polling loop rather than `wait -n`, which needs bash 4.3+
# (macOS ships bash 3.2).
while kill -0 "$BACKEND" 2>/dev/null && kill -0 "$TELEPHONY" 2>/dev/null; do sleep 1; done
echo "A service exited; stopping the other." >&2
