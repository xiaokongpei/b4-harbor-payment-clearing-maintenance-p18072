#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-python3}"

"$PYTHON_BIN" "$ROOT/verification/generate_trial_and_audit.py"
"$PYTHON_BIN" "$ROOT/verification/run_mutation_test.py"
