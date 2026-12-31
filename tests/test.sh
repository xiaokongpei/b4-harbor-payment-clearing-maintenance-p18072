#!/usr/bin/env bash
set -uo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ -n "${WORKSPACE_DIR:-}" ]; then
  WORKSPACE="$WORKSPACE_DIR"
elif [ -d "/workspace/app" ]; then
  WORKSPACE="/workspace"
elif [ -d "$SCRIPT_DIR/../environment/app" ]; then
  WORKSPACE="$(cd "$SCRIPT_DIR/../environment" && pwd)"
else
  echo "ERROR: WORKSPACE_DIR 'app/' not found" >&2
  exit 1
fi

PYTHON_BIN="${PYTHON_BIN:-python3}"

PYTHONPATH="$WORKSPACE" "$PYTHON_BIN" -m pytest -v "$SCRIPT_DIR/test_outputs.py" "$@"
RC=$?

REWARD_DIR="${HARBOR_VERIFIER_LOG_DIR:-/logs/verifier}"
if [ -d "$REWARD_DIR" ] || mkdir -p "$REWARD_DIR" 2>/dev/null; then
  if [ "$RC" -eq 0 ] && [ -w "$REWARD_DIR" ]; then
    echo "1" > "$REWARD_DIR/reward.txt"
  elif [ -w "$REWARD_DIR" ]; then
    echo "0" > "$REWARD_DIR/reward.txt"
  fi
fi

exit "$RC"
