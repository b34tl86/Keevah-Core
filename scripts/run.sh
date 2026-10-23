#!/usr/bin/env bash
# Start the NextGen Receptionist backend (FastAPI) and telephony service (FastAGI + AudioSocket).
set -euo pipefail
cd "$(dirname "$0")/.."

[ -f .env ] || { echo "Missing .env - copy .env.example to .env and fill it in." >&2; exit 1; }
PY=.venv/bin/python
[ -x "$PY" ] || { echo "Missing .venv - see README 'Quick start'." >&2; exit 1; }

"$PY" -m scripts.seed_db

# One worker: the live-call registry that feeds the dashboard lives in process memory.
# --proxy-headers lets /internal/* recognise requests that came through the reverse proxy.
"$PY" -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --workers 1 \
    --proxy-headers --forwarded-allow-ips=127.0.0.1 &
BACKEND=$!
"$PY" -m telephony.server &
TELEPHONY=$!

stop() { kill "$BACKEND" "$TELEPHONY" 2>/dev/null || true; wait || true; }
trap stop INT TERM

echo "Backend   PID $BACKEND  -> http://127.0.0.1:8000"
echo "Telephony PID $TELEPHONY -> FastAGI 127.0.0.1:4573, AudioSocket 127.0.0.1:9092"
wait -n
echo "A service exited; stopping the other." >&2
stop
