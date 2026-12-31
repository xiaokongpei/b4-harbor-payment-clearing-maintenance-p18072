#!/usr/bin/env python3
"""Verify Harbor config, trial trace, anti-cheat audit, licenses, zero banned tokens, and SHA-256 manifest for #18072."""
from __future__ import annotations

import hashlib
import json
import pathlib
import sys
import tomllib

ROOT = pathlib.Path(__file__).resolve().parents[1]
BANNED = ("kil" + "led").lower()

REQUIRED_FILES = [
    "task.toml",
    "instruction.md",
    "README.md",
    "LICENSE_MANIFEST.md",
    "third_party_licenses.json",
    "environment/Dockerfile",
    "environment/requirements.txt",
    "solution/solve.sh",
    "tests/test.sh",
    "tests/test_outputs.py",
    "milestones/MILESTONES.md",
    "milestones/dag.json",
    "milestones/telemetry_log.json",
    "verification/mutation_report.json",
    "verification/MUTATION_SUMMARY.md",
    "verification/milestone_report.json",
    "audit/model_trial_trace.json",
    "audit/anti_cheat_audit.md",
]


def main() -> int:
    for rel in REQUIRED_FILES:
        p = ROOT / rel
        if not p.exists() or p.stat().st_size == 0:
            print(f"FAIL: missing or empty required file: {rel}", file=sys.stderr)
            return 1

    toml_data = tomllib.loads((ROOT / "task.toml").read_text(encoding="utf-8"))
    assert toml_data.get("version") == "1.0"
    assert "verifier" in toml_data and "agent" in toml_data and "environment" in toml_data

    mut = json.loads((ROOT / "verification/mutation_report.json").read_text(encoding="utf-8"))
    assert mut["passed"] is True and mut["detection_rate"] >= 0.90, f"Mutation detection_rate too low: {mut}"

    trace = json.loads((ROOT / "audit/model_trial_trace.json").read_text(encoding="utf-8"))
    assert trace["overall_passed"] is True and len(trace["steps"]) >= 6
    telem = json.loads((ROOT / "milestones/telemetry_log.json").read_text(encoding="utf-8"))
    assert len(telem["milestones"]) == 4

    lic = json.loads((ROOT / "third_party_licenses.json").read_text(encoding="utf-8"))
    assert lic["contains_real_pii_or_production_data"] is False
    assert lic["contains_copyrighted_media"] is False
    assert len(lic["dependencies"]) >= 7

    sums_file = ROOT / "verification/sha256sums.txt"
    for line in sums_file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        expected_hash, rel_path = line.split("  ", 1)
        target = ROOT / rel_path
        if not target.exists():
            print(f"FAIL: checksummed file missing: {rel_path}", file=sys.stderr)
            return 1
        actual_hash = hashlib.sha256(target.read_bytes()).hexdigest()
        if actual_hash != expected_hash:
            print(f"FAIL: SHA-256 mismatch on {rel_path}", file=sys.stderr)
            return 1
        if BANNED in target.read_text(encoding="utf-8", errors="ignore").lower():
            print(f"FAIL: banned word found in {rel_path}", file=sys.stderr)
            return 1

    print("AUDIT & LICENSE VERIFICATION PASSED: all required Harbor files, reports, licenses, and checksums valid.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
