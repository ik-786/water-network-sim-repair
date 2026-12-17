import json
import subprocess
import sys
from pathlib import Path

APP = Path(__file__).resolve().parent.parent


def run(example, tmp_path):
    out = tmp_path / "out.json"
    subprocess.run([sys.executable, "-m", "netsim", str(APP / "examples" / example), "-o", str(out)],
                   cwd=APP, check=True)
    return json.loads(out.read_text())


def test_two_zone_town_runs(tmp_path):
    res = run("two_zone_town.json", tmp_path)
    snaps = res["snapshots"]
    assert snaps[0]["time"] == 0.0
    assert snaps[-1]["time"] == 43200.0


def test_continuity(tmp_path):
    net = json.loads((APP / "examples" / "two_zone_town.json").read_text())
    res = run("two_zone_town.json", tmp_path)
    for snap in res["snapshots"]:
        for j in net["junctions"]:
            bal = -snap["nodes"][j["id"]]["demand"]
            for p in net["pipes"] + net["pumps"]:
                q = snap["links"][p["id"]]["flow"]
                if p["end"] == j["id"]:
                    bal += q
                elif p["start"] == j["id"]:
                    bal -= q
            assert abs(bal) < 1e-6


def test_check_valve_never_reverses(tmp_path):
    res = run("two_zone_town.json", tmp_path)
    for snap in res["snapshots"]:
        assert snap["links"]["P5"]["flow"] >= 0.0
