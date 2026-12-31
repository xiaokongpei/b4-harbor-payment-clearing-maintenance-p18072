#!/usr/bin/env python3
"""Executable milestone checkpoint M4 for Order #18072."""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
WORKSPACE = pathlib.Path(os.environ.get("WORKSPACE_DIR", str(ROOT / "environment")))
env = dict(os.environ)
env["PYTHONPATH"] = str(WORKSPACE)
cmd = [sys.executable, "-m", "pytest", "-q", str(ROOT / "tests/test_outputs.py"), "-k", "test_31 or test_32 or test_33 or test_34 or test_35 or test_36"]
raise SystemExit(subprocess.call(cmd, env=env))
