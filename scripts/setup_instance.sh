#!/usr/bin/env bash
# Create the local nanobot instance from deploy/nanobot-config.json and link the GEP skill.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
PY="${GEP_PY:-/data/heyuhang/gep_env/bin/python}"
GEP_HOME="$ROOT/.nanobot-gep"

if [ ! -f "$GEP_HOME/config.json" ]; then
  "$(dirname "$PY")/nanobot" --home "$GEP_HOME" onboard < /dev/null
  sed -e "s#\${GEP_HOME}#$GEP_HOME#g" -e "s#\${GEP_ROOT}#$ROOT#g" "$ROOT/deploy/nanobot-config.json" > "$GEP_HOME/config.json"
  chmod 700 "$GEP_HOME"
fi
mkdir -p "$GEP_HOME/workspace/skills" "$ROOT/data/snapshots"
cp "$ROOT/deploy/SOUL.md" "$GEP_HOME/workspace/SOUL.md"
ln -sfn "$ROOT/skills/gep-accounting" "$GEP_HOME/workspace/skills/gep-accounting"
echo "instance ready: $GEP_HOME"
