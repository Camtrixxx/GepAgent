#!/usr/bin/env bash
# One web process; nanobot runs inside it and owns its GEP MCP child.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
# Load deployment settings for start/stop/status alike. Exported settings take
# precedence so an alternate port can still be managed from the command line.
WEB_HOST="${GEP_WEB_HOST-}"
WEB_PORT="${GEP_WEB_PORT-}"
BIN="${GEP_BIN-}"
if [ -f "$ROOT/.env" ]; then set -a; . "$ROOT/.env"; set +a; fi
WEB_HOST="${WEB_HOST:-${GEP_WEB_HOST:-0.0.0.0}}"
WEB_PORT="${WEB_PORT:-${GEP_WEB_PORT:-8780}}"
BIN="${BIN:-${GEP_BIN:-/data/heyuhang/gep_env/bin}}"
LOG="$ROOT/logs"
mkdir -p "$LOG"
WEB_LOG="$LOG/web-$WEB_PORT.log"

pid_on() { ss -ltnp 2>/dev/null | awk -v port=":$WEB_PORT" '$4 ~ port"$" {print}' | sed -n 's/.*pid=\([0-9]*\).*/\1/p' | head -1; }
owned_pid() {
  local pid
  pid="$(pid_on)"
  if [ -n "$pid" ] && [ "$(readlink "/proc/$pid/cwd")" = "$ROOT" ] && tr '\0' ' ' < "/proc/$pid/cmdline" | grep -q 'uvicorn gep_web.app:app'; then
    echo "$pid"
  fi
}
start() {
  if [ -n "$(pid_on)" ]; then
    if [ -z "$(owned_pid)" ]; then echo "Port $WEB_PORT is used by another process" >&2; return 1; fi
    status; return
  fi
  cd "$ROOT"
  setsid "$BIN/python" -m uvicorn gep_web.app:app --host "$WEB_HOST" --port "$WEB_PORT" > "$WEB_LOG" 2>&1 < /dev/null &
  local pid=$!
  local check_host
  case "$WEB_HOST" in
    0.0.0.0) check_host=127.0.0.1 ;;
    ::) check_host='[::1]' ;;
    *:*) check_host="[$WEB_HOST]" ;;
    *) check_host="$WEB_HOST" ;;
  esac
  for _ in $(seq 30); do
    if curl --noproxy '*' -fsS "http://$check_host:$WEB_PORT/api/health" >/dev/null 2>&1; then status; return; fi
    if ! kill -0 "$pid" 2>/dev/null; then echo "Startup failed; see $WEB_LOG" >&2; return 1; fi
    sleep 1
  done
  echo "Startup timed out; see $WEB_LOG" >&2
  return 1
}
stop() {
  local pid
  pid="$(owned_pid)"
  if [ -z "$pid" ]; then echo "Workbench is not running"; return; fi
  kill "$pid"
  for _ in $(seq 30); do if ! kill -0 "$pid" 2>/dev/null; then echo "Workbench stopped"; return; fi; sleep 1; done
  echo "Still shutting down; see $WEB_LOG" >&2
  return 1
}
status() {
  if [ -n "$(owned_pid)" ]; then
    local address
    address="$(ss -ltn 2>/dev/null | awk -v port=":$WEB_PORT" '$4 ~ port"$" {print $4; exit}')"
    echo "Workbench listening on $address (HTTP, no login required)"
  else
    echo "Workbench stopped"
  fi
}
case "${1:-status}" in
  start) start ;; stop) stop ;; restart) stop; start ;; status) status ;;
  *) echo "usage: $0 start|stop|restart|status"; exit 2 ;;
esac
