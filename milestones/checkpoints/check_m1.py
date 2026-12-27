#!/usr/bin/env python3
"""Executable checkpoint for M1 (Resumable Chunked Upload & SHA-256 Merge)."""
from __future__ import annotations

import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
WS = os.environ.get("WORKSPACE_DIR", str(ROOT / "environment"))
env = dict(os.environ, PYTHONPATH=WS)
proc = subprocess.run(
    [sys.executable, "-m", "pytest", "-q", str(ROOT / "tests/test_outputs.py"), "-k", "_m1_"],
    env=env,
)
raise SystemExit(proc.returncode)
