#!/usr/bin/env bash
# Uruchamia cały stack (PLC Modbus TCP + dashboard HMI) w jednym środowisku.
# Używane lokalnie, w kontenerze Docker i w GitHub Codespaces.
set -euo pipefail

cd "$(dirname "$0")/.."
PY="${PYTHON:-python}"

PLC_PORT="${DP2_PLC_PORT:-5020}"

cleanup() {
  if [[ -n "${PLC_PID:-}" ]] && kill -0 "$PLC_PID" 2>/dev/null; then
    kill "$PLC_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

echo "[dp2] Start PLC (Modbus TCP, port ${PLC_PORT})..."
"$PY" -m dp2.modbus_server &
PLC_PID=$!

# Czekaj aż serwer Modbus zacznie nasłuchiwać (max ~10 s)
for _ in $(seq 1 50); do
  if "$PY" - "$PLC_PORT" <<'PYEOF'
import socket, sys
s = socket.socket()
s.settimeout(0.2)
sys.exit(0 if s.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PYEOF
  then
    break
  fi
  if ! kill -0 "$PLC_PID" 2>/dev/null; then
    echo "[dp2] PLC zakończył się nieoczekiwanie" >&2
    exit 1
  fi
  sleep 0.2
done

echo "[dp2] Start dashboardu HMI (http://${DP2_DASH_HOST:-127.0.0.1}:${DP2_DASH_PORT:-8050})..."
"$PY" -m dp2.dashboard
