#!/usr/bin/env bash
# Start the isolated Shenzhen workbench. No network or model call at startup.
set -eu
cd "$(dirname "$0")/.."
python_bin="${GEP_SZ_PY:-../gep_sz_env/bin/python}"
if [[ ! -x "$python_bin" ]]; then python_bin=python; fi
export GEP_SZ_MODEL="${GEP_SZ_MODEL-kimi-k3.1-pro}"
if [[ -n "$GEP_SZ_MODEL" && -f .env && -z "${MOONSHOT_API_KEY:-}" ]]; then
  set -a
  source .env
  set +a
fi
exec "$python_bin" -m uvicorn shenzhen.app:app --host "${GEP_SZ_HOST:-127.0.0.1}" --port "${GEP_SZ_PORT:-8781}"
