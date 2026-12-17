"""Runs the task's verifier on this machine, without Docker.

    python scripts/run_local.py --oracle         # reference solution, expect reward 1
    python scripts/run_local.py --null           # the simulator as shipped, expect reward 0
    python scripts/run_local.py --bug NAME       # reference with one planted defect, expect 0
    python scripts/run_local.py --all            # all of the above, fails on any surprise
    python scripts/run_local.py --matrix         # which hidden network catches which defect

It mirrors the container layout in a scratch directory (APP_DIR, TESTS_DIR,
LOGS_DIR). Docker is the reference way to run the task; this is for fast
iteration and for CI.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "validation"))
sys.path.insert(0, str(ROOT / "tests"))
import bugs  # noqa: E402
import netcheck  # noqa: E402

PKG = ROOT / "solution" / "netsim"


def write_variant(app: Path, bug_list) -> None:
    sources = {p.name: p.read_text() for p in PKG.glob("*.py")}
    dest = app / "netsim"
    dest.mkdir(parents=True)
    for name, text in bugs.apply(sources, bug_list).items():
        (dest / name).write_text(text)


def run(mode: str, bug_name: str | None = None, quiet: bool = False) -> int:
    with tempfile.TemporaryDirectory(prefix="wnsr_") as tmp:
        tmp = Path(tmp)
        app, tests, logs = tmp / "app", tmp / "tests", tmp / "logs"
        shutil.copytree(ROOT / "environment" / "app", app)
        shutil.copytree(ROOT / "tests", tests)
        env = {**os.environ, "APP_DIR": str(app), "TESTS_DIR": str(tests), "LOGS_DIR": str(logs)}
        if mode == "oracle":
            subprocess.run(["bash", str(ROOT / "solution" / "solve.sh")], env=env, check=True)
        elif mode == "bug":
            shutil.rmtree(app / "netsim")
            write_variant(app, [b for b in bugs.BUGS if b.name == bug_name])
        proc = subprocess.run(["bash", str(tests / "test.sh")], env=env, capture_output=True, text=True)
        reward = int((logs / "reward.txt").read_text().strip())
        if not quiet:
            print(proc.stdout[-3000:])
        return reward


def matrix() -> int:
    """For every defect, which hidden networks reject it."""
    cases = sorted((ROOT / "tests" / "cases").glob("*.json"))
    short = [c.stem for c in cases]
    print("| defect | " + " | ".join(short) + " | caught by |")
    print("|---|" + "---|" * (len(cases) + 1))
    uncaught = 0
    for b in [None] + bugs.BUGS:
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp)
            write_variant(app, [] if b is None else [b])
            row = []
            for c in cases:
                out = app / "r.json"
                proc = subprocess.run([sys.executable, "-m", "netsim", str(c), "-o", str(out)],
                                      cwd=app, capture_output=True, text=True, timeout=300)
                if proc.returncode:
                    row.append("error")
                    continue
                try:
                    netcheck.check(json.loads(c.read_text()), json.loads(out.read_text()))
                    row.append("-")
                except netcheck.Failure:
                    row.append("**fail**")
        n = sum(r != "-" for r in row)
        name = "reference" if b is None else f"`{b.name}`"
        print(f"| {name} | " + " | ".join(row) + f" | {n} |")
        if (b is None and n) or (b is not None and not n):
            uncaught += 1
    return 1 if uncaught else 0


def main() -> int:
    p = argparse.ArgumentParser()
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--oracle", action="store_true")
    g.add_argument("--null", action="store_true")
    g.add_argument("--bug", choices=[b.name for b in bugs.BUGS])
    g.add_argument("--all", action="store_true")
    g.add_argument("--matrix", action="store_true")
    a = p.parse_args()

    if a.matrix:
        return matrix()
    if a.all:
        failures = 0
        checks = [("oracle", None, 1), ("null", None, 0)] + [("bug", b.name, 0) for b in bugs.BUGS]
        for mode, name, want in checks:
            got = run(mode, name, quiet=True)
            label = mode if name is None else f"bug {name}"
            mark = "ok" if got == want else "UNEXPECTED"
            print(f"{label:34s} reward {got} (want {want})  {mark}")
            failures += got != want
        return 1 if failures else 0
    mode = "oracle" if a.oracle else "null" if a.null else "bug"
    reward = run(mode, a.bug)
    print(f"reward: {reward}")
    return 0
if __name__ == "__main__":
    sys.exit(main())
