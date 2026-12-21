#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
uv_command="${UV_BIN:-$HOME/.local/bin/uv}"
if [ ! -f frontend/dist/index.html ]; then
    (cd frontend && npm ci && npm run build)
fi
exec "$uv_command" run --project backend uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
