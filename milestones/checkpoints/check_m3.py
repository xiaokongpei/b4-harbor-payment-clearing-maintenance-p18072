#!/usr/bin/env python3
"""Executable milestone checkpoint M3 for Order #18072."""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKSPACE = pathlib.Path(os.environ.get("WORKSPACE_DIR", str(ROOT / "environment")))
env = dict(os.environ)
env["PYTHONPATH"] = str(WORKSPACE)
cmd = [sys.executable, "-m", "pytest", "-q", str(ROOT / "tests/test_outputs.py"), "-k", "test_25 or test_26 or test_27 or test_28 or test_29 or test_30"]
raise SystemExit(subprocess.call(cmd, env=env))
