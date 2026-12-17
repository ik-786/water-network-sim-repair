"""Verifier for the water network simulator repair task.

Runs /app's `python -m netsim` on networks the agent has not seen and checks
every snapshot with netcheck.py, which tests the physics and the time stepping
directly instead of comparing against stored answers.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import netcheck  # noqa: E402

APP = Path(os.environ.get("APP_DIR", "/app"))
CASES = sorted((HERE / "cases").glob("*.json"))
TIME_LIMIT = 120


@pytest.mark.parametrize("case_path", CASES, ids=[c.stem for c in CASES])
def test_network(case_path, tmp_path):
    out = tmp_path / "results.json"
    env = {**os.environ, "PYTHONPATH": str(APP)}
    proc = subprocess.run([sys.executable, "-m", "netsim", str(case_path), "-o", str(out)],
                          cwd=tmp_path, env=env, capture_output=True, text=True, timeout=TIME_LIMIT)
    assert proc.returncode == 0, f"netsim exited with {proc.returncode}: {proc.stderr[-1500:]}"
    assert out.exists(), "netsim did not write the results file"
    case = json.loads(case_path.read_text())
    netcheck.check(case, json.loads(out.read_text()))


def test_cases_present():
    assert len(CASES) >= 10
