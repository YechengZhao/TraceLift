#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
command -v redis-server >/dev/null || { echo "redis-server not found"; exit 1; }
python - <<'PY'
import socket
for port in [16379,18018]:
    with socket.socket() as s:
        s.bind(("127.0.0.1", port))
PY
for name in ${!TL_@}; do unset "$name"; done
work=$(mktemp -d)
export TRACELIFT_DATA="$work" TL_REDIS_URL="redis://127.0.0.1:16379/1"
echo "Test output: $work"
pids=()
cleanup() {
    for pid in "${pids[@]}"; do kill "$pid" 2>/dev/null || true; done
    wait || true
}
trap cleanup EXIT
redis-server --bind 127.0.0.1 --port 16379 --save "" --dir "$work" > "$work/redis.log" 2>&1 & pids+=("$!")
python -m uvicorn app.main:app --host 127.0.0.1 --port 18018 > "$work/api.log" 2>&1 & pids+=("$!")
python -m celery -A app.worker:celery worker -P threads -c 4 -l WARNING > "$work/worker.log" 2>&1 & pids+=("$!")
sleep 5
for pid in "${pids[@]}"; do kill -0 "$pid"; done
for i in 1 2 3; do
    python scripts/stress.py --port 18018 > "$work/load$i.json"
    head -n 16 "$work/load$i.json"
done
