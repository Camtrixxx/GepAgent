#!/usr/bin/env bash
# Start / stop the GEP workbench: agent API (nanobot serve :8900) + web app (:8780).
# Usage: scripts/workbench.sh start|stop|status
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
BIN="${GEP_BIN:-/data/heyuhang/gep_env/bin}"
LOG="$ROOT/logs"; mkdir -p "$LOG"
WEB_PORT="${GEP_WEB_PORT:-8780}"
AGENT_PORT=8900

pid_on() { ss -ltnp 2>/dev/null | grep ":$1 " | grep -o 'pid=[0-9]*' | head -1 | cut -d= -f2; }

start() {
  cd "$ROOT"
  set -a; . ./.env; set +a
  if [ -z "$(pid_on $AGENT_PORT)" ]; then
    setsid "$BIN/nanobot" --home "$ROOT/.nanobot-gep" serve --timeout 900 > "$LOG/agent.log" 2>&1 < /dev/null &
  fi
  if [ -z "$(pid_on $WEB_PORT)" ]; then
    setsid "$BIN/python" -m uvicorn gep_web.app:app --host 127.0.0.1 --port "$WEB_PORT" > "$LOG/web.log" 2>&1 < /dev/null &
  fi
  for _ in $(seq 30); do [ -n "$(pid_on $WEB_PORT)" ] && [ -n "$(pid_on $AGENT_PORT)" ] && break; sleep 1; done
  status
}

stop() {
  for p in $WEB_PORT $AGENT_PORT; do pid=$(pid_on $p); [ -n "$pid" ] && kill "$pid" && echo "stopped :$p"; done
  return 0
}

status() {
  echo "web   :$WEB_PORT  $( [ -n "$(pid_on $WEB_PORT)" ] && echo running || echo stopped )"
  echo "agent :$AGENT_PORT  $( [ -n "$(pid_on $AGENT_PORT)" ] && echo running || echo stopped )"
  echo "open  http://127.0.0.1:$WEB_PORT  (forward the port: ssh -N -L $WEB_PORT:127.0.0.1:$WEB_PORT <server>)"
}

case "${1:-status}" in start) start ;; stop) stop ;; status) status ;; *) echo "usage: $0 start|stop|status"; exit 2 ;; esac
