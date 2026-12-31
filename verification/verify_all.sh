#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-python3}"
VERIF_DIR="$ROOT/verification"
mkdir -p "$VERIF_DIR"

TMP_BASE="$(mktemp -d "${TMPDIR:-/tmp}/harbor_p18072_verify.XXXXXX")"
trap 'rm -rf "$TMP_BASE"' EXIT

echo "=== 1. Empty Submission Baseline Check (Expected: 12 legacy PASS, 24 evolution FAIL, reward=0, exit != 0) ==="
cp -R "$ROOT/environment" "$TMP_BASE/empty_ws"
mkdir -p "$TMP_BASE/empty_logs"
set +e
WORKSPACE_DIR="$TMP_BASE/empty_ws" HARBOR_VERIFIER_LOG_DIR="$TMP_BASE/empty_logs" PYTHON_BIN="$PYTHON_BIN" bash "$ROOT/tests/test.sh" > "$VERIF_DIR/empty_submission.log" 2>&1
EMPTY_RC=$?
set -e
EMPTY_REWARD="$(cat "$TMP_BASE/empty_logs/reward.txt")"
echo "Empty submission exit code: $EMPTY_RC | reward.txt: $EMPTY_REWARD"
tail -n 3 "$VERIF_DIR/empty_submission.log"
if [ "$EMPTY_RC" -eq 0 ] || [ "$EMPTY_REWARD" != "0" ]; then
  echo "ERROR: Empty submission check failed!" >&2
  exit 1
fi

echo ""
echo "=== 2. Oracle Solution Verification (Expected: 36/36 PASS, reward=1, exit 0) ==="
cp -R "$ROOT/environment" "$TMP_BASE/oracle_ws"
mkdir -p "$TMP_BASE/oracle_logs"
WORKSPACE_DIR="$TMP_BASE/oracle_ws" bash "$ROOT/solution/solve.sh"
WORKSPACE_DIR="$TMP_BASE/oracle_ws" HARBOR_VERIFIER_LOG_DIR="$TMP_BASE/oracle_logs" PYTHON_BIN="$PYTHON_BIN" bash "$ROOT/tests/test.sh" --junitxml="$VERIF_DIR/junit_oracle.xml" > "$VERIF_DIR/oracle_pass.log" 2>&1
ORACLE_RC=$?
ORACLE_REWARD="$(cat "$TMP_BASE/oracle_logs/reward.txt")"
echo "Oracle solution exit code: $ORACLE_RC | reward.txt: $ORACLE_REWARD"
tail -n 3 "$VERIF_DIR/oracle_pass.log"
if [ "$ORACLE_RC" -ne 0 ] || [ "$ORACLE_REWARD" != "1" ]; then
  echo "ERROR: Oracle verification failed!" >&2
  exit 1
fi

{
  echo "=== EMPTY SUBMISSION (BASELINE) ==="
  cat "$VERIF_DIR/empty_submission.log"
  echo ""
  echo "=== ORACLE SOLUTION ==="
  cat "$VERIF_DIR/oracle_pass.log"
} > "$VERIF_DIR/baseline_vs_oracle.log"

echo ""
echo "=== 3 & 4. Milestones M1-M4, Anti-Cheat & 18-Mutant Suite ==="
PYTHON_BIN="$PYTHON_BIN" bash "$ROOT/verification/run_mutation_and_milestones.sh"

echo ""
echo "=== 5. Partial-Implementation Anti-Cheat Check (Only M1+M2 copied, Expected: FAIL) ==="
cp -R "$ROOT/environment" "$TMP_BASE/partial_ws"
cp "$ROOT/solution/patch_files/app/fx_engine.py" "$TMP_BASE/partial_ws/app/fx_engine.py"
cp "$ROOT/solution/patch_files/app/split_engine.py" "$TMP_BASE/partial_ws/app/split_engine.py"
set +e
WORKSPACE_DIR="$TMP_BASE/partial_ws" PYTHON_BIN="$PYTHON_BIN" bash "$ROOT/tests/test.sh" > "$VERIF_DIR/partial_submission.log" 2>&1
PARTIAL_RC=$?
set -e
echo "Partial implementation exit code: $PARTIAL_RC (expected non-zero)"
if [ "$PARTIAL_RC" -eq 0 ]; then
  echo "ERROR: Partial implementation unexpectedly passed!" >&2
  exit 1
fi

echo ""
echo "=== 6. Refresh Checksums & Run Audit/License Verification ==="
"$PYTHON_BIN" - "$ROOT" <<'PY'
import hashlib, pathlib, shutil, sys
root = pathlib.Path(sys.argv[1])
for c in list(root.rglob("__pycache__")) + list(root.rglob(".pytest_cache")):
    if c.is_dir():
        shutil.rmtree(c)
sums_path = root / "verification/sha256sums.txt"
lines = []
for f in sorted(root.rglob("*")):
    if f.is_file() and f != sums_path and ".git/" not in f.as_posix() and not f.name.startswith("."):
        rel = f.relative_to(root).as_posix()
        lines.append(f"{hashlib.sha256(f.read_bytes()).hexdigest()}  {rel}")
sums_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
PY

"$PYTHON_BIN" "$ROOT/verification/verify_audit_and_licenses.py"

echo ""
echo "ALL HARBOR P18072 VERIFICATIONS PASSED!"
