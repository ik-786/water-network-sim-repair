"""Writes environment/app/netsim: the reference solution with every planted defect applied.

    python dev/build_env.py           # write it
    python dev/build_env.py --check   # fail if the committed copy is out of date (used in CI)
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "validation"))
import bugs  # noqa: E402

SRC = ROOT / "solution" / "netsim"
DEST = ROOT / "environment" / "app" / "netsim"


def main() -> int:
    sources = {p.name: p.read_text() for p in sorted(SRC.glob("*.py"))}
    broken = bugs.apply(sources, bugs.BUGS)
    if "--check" in sys.argv:
        stale = [n for n, t in broken.items() if not (DEST / n).exists() or (DEST / n).read_text() != t]
        extra = [p.name for p in DEST.glob("*.py") if p.name not in broken]
        if stale or extra:
            print("environment/app/netsim is out of date:", ", ".join(stale + extra))
            return 1
        print("environment/app/netsim is up to date")
        return 0
    DEST.mkdir(parents=True, exist_ok=True)
    for p in DEST.glob("*.py"):
        p.unlink()
    for name, text in broken.items():
        (DEST / name).write_text(text)
    print(f"wrote {len(broken)} files to {DEST.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
