#!/usr/bin/env bash
# Auto-start symulatora w GitHub Codespaces / devcontainerze (postStartCommand).
# Logi: /tmp/dp2/plc.log i /tmp/dp2/dashboard.log
set -euo pipefail

cd "$(dirname "$0")/.."
mkdir -p /tmp/dp2

# Zatrzymaj procesy z poprzedniego uruchomienia kontenera (jeśli jeszcze żyją)
for name in dashboard plc; do
  if [[ -f "/tmp/dp2/${name}.pid" ]]; then
    kill "$(cat "/tmp/dp2/${name}.pid")" 2>/dev/null || true
    rm -f "/tmp/dp2/${name}.pid"
  fi
done

export DP2_DASH_HOST="${DP2_DASH_HOST:-0.0.0.0}"
export DP2_DASH_PORT="${DP2_DASH_PORT:-8050}"
export DP2_PLC_HOST="${DP2_PLC_HOST:-127.0.0.1}"
export DP2_PLC_PORT="${DP2_PLC_PORT:-5020}"

nohup python -m dp2.modbus_server > /tmp/dp2/plc.log 2>&1 &
echo $! > /tmp/dp2/plc.pid

for _ in $(seq 1 50); do
  if python - "$DP2_PLC_PORT" <<'PYEOF'
import socket, sys
s = socket.socket()
s.settimeout(0.2)
sys.exit(0 if s.connect_ex(("127.0.0.1", int(sys.argv[1]))) == 0 else 1)
PYEOF
  then
    break
  fi
  sleep 0.2
done

nohup python -m dp2.dashboard > /tmp/dp2/dashboard.log 2>&1 &
echo $! > /tmp/dp2/dashboard.pid

echo "[dp2] PLC + dashboard wystartowały (port ${DP2_DASH_PORT}); logi w /tmp/dp2/"
if [[ -n "${CODESPACE_NAME:-}" ]]; then
  echo "[dp2] Dashboard w Codespaces: https://${CODESPACE_NAME}-${DP2_DASH_PORT}.${GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN:-app.github.dev}"
  echo "[dp2] (na swoim komputerze NIE otwieraj http://127.0.0.1:${DP2_DASH_PORT} – użyj linku powyżej lub zakładki Ports)"
fi
