#!/usr/bin/env python3
"""Executable milestone checkpoint M1 for Order #18072."""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKSPACE = pathlib.Path(os.environ.get("WORKSPACE_DIR", str(ROOT / "environment")))
env = dict(os.environ)
env["PYTHONPATH"] = str(WORKSPACE)
cmd = [sys.executable, "-m", "pytest", "-q", str(ROOT / "tests/test_outputs.py"), "-k", "test_13 or test_14 or test_15 or test_16 or test_17 or test_18"]
raise SystemExit(subprocess.call(cmd, env=env))
