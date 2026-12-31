#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [ -n "${WORKSPACE_DIR:-}" ]; then
  TARGET_DIR="$WORKSPACE_DIR"
elif [ -d "/workspace/app" ]; then
  TARGET_DIR="/workspace"
elif [ -d "$SCRIPT_DIR/../environment/app" ]; then
  TARGET_DIR="$(cd "$SCRIPT_DIR/../environment" && pwd)"
else
  echo "ERROR: Target workspace 'app/' not found." >&2
  exit 1
fi

cp "$SCRIPT_DIR/patch_files/app/fx_engine.py" "$TARGET_DIR/app/fx_engine.py"
cp "$SCRIPT_DIR/patch_files/app/split_engine.py" "$TARGET_DIR/app/split_engine.py"
cp "$SCRIPT_DIR/patch_files/app/dispute_engine.py" "$TARGET_DIR/app/dispute_engine.py"
cp "$SCRIPT_DIR/patch_files/app/payout_reconciler.py" "$TARGET_DIR/app/payout_reconciler.py"

echo "Applied oracle Payment Clearing Continuous Maintenance solution (R1-R4) to $TARGET_DIR/app"
