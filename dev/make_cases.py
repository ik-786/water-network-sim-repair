"""Builds the hidden test networks in tests/cases/.

    python dev/make_cases.py            # write the cases and print what each one exercises

Every case is a hand-designed network (the last one is generated from a seed).
Each targets a part of the specification that is easy to get subtly wrong.
After writing a case, the script runs the reference solution on it, checks the
result with tests/netcheck.py and prints a short census: flow regimes seen,
links that closed, PRV states, tank events. A case that does not exercise
what it was designed for is a bug in this script, so the census is part of the
review.
"""

from __future__ import annotations

import json
import math
import random
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CASES = ROOT / "tests" / "cases"
sys.path.insert(0, str(ROOT / "tests"))
import netcheck  # noqa: E402


def J(i, z, d=0.0, pat=None):
    j = {"id": i, "elevation": z, "demand": d}
    if pat:
        j["pattern"] = pat
    return j


def P(i, s, e, L, D, eps, K=0.0, cv=False, status=None):
    p = {"id": i, "start": s, "end": e, "length": L, "diameter": D, "roughness": eps}
    if K:
        p["minor_loss"] = K
    if cv:
        p["check_valve"] = True
    if status:
        p["status"] = status
    return p


# --------------------------------------------------------------------------- cases


def reverse_flow_minor_losses():
    """Two reservoirs feed a looped grid. Several pipes are drawn against the flow and have
    fittings (minor losses), so their flow is negative. One check valve has to shut."""
    return {
        "units": "SI",
        "reservoirs": [{"id": "HILL", "head": 82.0}, {"id": "RIVER", "head": 64.0}],
        "junctions": [J("A", 30, 12), J("B", 28, 9), J("C", 25, 15), J("D", 31, 6),
                      J("E", 27, 11), J("F", 22, 8), J("G", 35, 0.0)],
        "pipes": [
            P("p1", "HILL", "A", 900, 250, 0.1, K=3.0),
            P("p2", "B", "A", 450, 150, 0.1, K=8.0),  # flows A -> B: reverse
            P("p3", "B", "C", 380, 150, 0.1, K=2.5),
            P("p4", "D", "A", 520, 125, 0.1, K=6.0),  # reverse
            P("p5", "E", "D", 610, 100, 0.1, K=4.0),  # reverse
            P("p6", "C", "E", 300, 100, 0.1),
            P("p7", "F", "C", 420, 150, 0.1, K=10.0),  # flows C -> F? depends on RIVER
            P("p8", "RIVER", "F", 1100, 200, 0.2, K=1.5),
            P("p9", "E", "F", 350, 100, 0.1, K=3.0),
            P("p10", "G", "D", 200, 80, 0.05, cv=True),  # G is a dead end on a hill: valve shuts
            P("p11", "C", "G", 250, 80, 0.05, K=5.0),
        ],
    }


def warm_water_small_bore():
    """Water at about 50 C (nu = 0.553e-6 m^2/s) in a block of flats: risers and service
    lines from 12 mm to 40 mm put pipes in the laminar, transitional and turbulent ranges."""
    j = [J("main", 0.0, 0.0)]
    pipes = [P("feed", "CITY", "main", 40, 65, 0.02, K=4.0)]
    rng = random.Random(7)
    floors = 6
    for f in range(1, floors + 1):
        z = 3.0 * f
        j.append(J(f"r{f}", z, 0.0))
        pipes.append(P(f"riser{f}", f"r{f - 1}" if f > 1 else "main", f"r{f}", 3.0, 40 - 3 * f, 0.0015, K=0.5))
        for a in range(3):
            tap = f"f{f}a{a}"
            # small demands: a few in laminar flow, some transitional, some turbulent
            dem = [0.004, 0.02, 0.06, 0.12, 0.25][rng.randrange(5)]
            j.append(J(tap, z + 1.0, dem))
            pipes.append(P(f"svc{f}{a}", f"r{f}", tap, 6.0 + 2 * a, [12, 15, 20][a], 0.0015, K=2.0))
    return {"units": "SI", "viscosity": 0.553e-6,
            "reservoirs": [{"id": "CITY", "head": 45.0}], "junctions": j, "pipes": pipes}


def glycol_cooling_loop():
    """A closed process-cooling loop that carries a water-glycol mix (nu = 3.8e-6 m^2/s),
    pumped from a header tank. The higher viscosity puts mid-size pipes into transition."""
    return {
        "units": "SI", "viscosity": 3.8e-6, "duration": 0,
        "reservoirs": [{"id": "HDR", "head": 12.0}],
        "junctions": [J("s", 0.0), J("d", 0.0), J("x1", 1.0, 0.9), J("x2", 2.5, 0.6),
                      J("x3", 4.0, 0.4), J("x4", 1.5, 0.25), J("ret", 0.5, 0.05)],
        "pipes": [P("suction", "HDR", "s", 8, 80, 0.045),
                  P("h1", "d", "x1", 30, 65, 0.045, K=1.2),
                  P("h2", "x1", "x2", 25, 50, 0.045, K=0.8),
                  P("h3", "x2", "x3", 20, 40, 0.045, K=3.0),
                  P("b1", "x1", "x4", 18, 32, 0.045, K=6.0),
                  P("b2", "x4", "x3", 22, 25, 0.045),
                  P("r1", "x3", "ret", 45, 50, 0.045, K=2.0),
                  P("r2", "x4", "ret", 30, 20, 0.045, K=1.0)],
        "pumps": [{"id": "circ", "start": "s", "end": "d", "shutoff_head": 28.0, "coeff": 3.2, "exponent": 2.0}],
    }


def vfd_booster_station():
    """Two parallel boosters lift water to a high tank. Overnight a control slows them to 70 %
    speed; at that speed one smaller pump cannot reach the tank head and has to shut itself."""
    return {
        "units": "SI", "duration": 6 * 3600, "hydraulic_step": 3600, "pattern_step": 3600,
        "patterns": {"use": [1.0, 0.7, 0.5, 0.45, 0.6, 1.1]},
        "reservoirs": [{"id": "WELL", "head": 20.0}],
        "tanks": [{"id": "HIGH", "elevation": 58.0, "init_level": 3.0, "min_level": 0.5,
                   "max_level": 7.5, "diameter": 18.0}],
        "junctions": [J("suc", 18.0), J("dA", 18.0), J("dB", 18.0), J("hdr", 18.0),
                      J("town", 35.0, 22.0, "use"), J("hill", 48.0, 6.0, "use")],
        "pipes": [P("well", "WELL", "suc", 60, 300, 0.1, K=2.0),
                  P("ca", "dA", "hdr", 10, 200, 0.1, K=1.0),
                  P("cb", "dB", "hdr", 10, 150, 0.1, K=1.0),
                  P("rise", "hdr", "HIGH", 1800, 250, 0.1, K=3.0),
                  P("main", "HIGH", "town", 900, 250, 0.1, K=2.0),
                  P("spur", "town", "hill", 700, 100, 0.1, K=1.0)],
        "pumps": [{"id": "big", "start": "suc", "end": "dA", "shutoff_head": 78.0, "coeff": 0.004,
                   "exponent": 2.0},
                  {"id": "small", "start": "suc", "end": "dB", "shutoff_head": 66.0, "coeff": 0.03,
                   "exponent": 1.8}],
        "controls": [{"link": "big", "speed": 0.7, "at_time": 3600},
                     {"link": "small", "speed": 0.82, "at_time": 3600},
                     {"link": "big", "speed": 0.95, "at_time": 4 * 3600},
                     {"link": "small", "speed": 1.0, "at_time": 4 * 3600}],
    }


def pressure_zones_prv():
    """A trunk main feeds three lower pressure zones through PRVs. Zone 1 is regulated
    (active), zone 2 sits so high that its PRV cannot reach its setting and stays fully open,
    zone 3 is also fed from a second reservoir that holds its pressure above the setting, so
    its PRV shuts. Downstream nodes are well above datum, so pressure and head differ."""
    return {
        "units": "SI",
        "reservoirs": [{"id": "MAIN", "head": 140.0}, {"id": "SPRING", "head": 92.0}],
        "junctions": [J("t1", 95.0, 5.0), J("t2", 88.0, 4.0), J("t3", 80.0, 3.0),
                      J("z1in", 70.0), J("z1", 62.0, 9.0), J("z1b", 55.0, 6.0),
                      J("z2in", 108.0), J("z2", 112.0, 3.5),
                      J("z3in", 60.0), J("z3", 52.0, 4.0), J("z3b", 50.0, 2.0)],
        "pipes": [P("m1", "MAIN", "t1", 1500, 300, 0.1, K=2.0),
                  P("m2", "t1", "t2", 1200, 250, 0.1),
                  P("m3", "t2", "t3", 1000, 200, 0.1),
                  P("a1", "t2", "z1in", 300, 150, 0.1),
                  P("a2", "z1", "z1b", 500, 100, 0.1, K=1.0),
                  P("b1", "t1", "z2in", 400, 100, 0.1),
                  P("c1", "t3", "z3in", 250, 100, 0.1),
                  P("c2", "z3", "z3b", 300, 80, 0.1),
                  P("c3", "SPRING", "z3", 800, 150, 0.1, K=2.0)],
        "prvs": [{"id": "prv1", "start": "z1in", "end": "z1", "diameter": 150, "setting": 38.0, "minor_loss": 4.0},
                 {"id": "prv2", "start": "z2in", "end": "z2", "diameter": 100, "setting": 35.0, "minor_loss": 4.0},
                 {"id": "prv3", "start": "z3in", "end": "z3", "diameter": 100, "setting": 30.0, "minor_loss": 4.0}],
    }


def us_customary_town():
    """A small town in US customary units: gpm, ft, in, millifeet roughness, psi settings,
    a pump with a gpm curve, a PRV and an elevated tank with level controls, over 24 h."""
    return {
        "units": "US", "duration": 24 * 3600, "hydraulic_step": 3600, "pattern_step": 7200,
        "patterns": {"res": [0.5, 0.45, 0.7, 1.3, 1.1, 0.9, 0.95, 1.0, 1.25, 1.4, 1.0, 0.7]},
        "reservoirs": [{"id": "LAKE", "head": 610.0}],
        "tanks": [{"id": "TOWER", "elevation": 760.0, "init_level": 18.0, "min_level": 5.0,
                   "max_level": 30.0, "diameter": 40.0}],
        "junctions": [J("ps", 605.0), J("pd", 605.0), J("n1", 640.0, 150, "res"),
                      J("n2", 655.0, 220, "res"), J("n3", 668.0, 180, "res"), J("n4", 630.0, 90, "res"),
                      J("lowin", 600.0), J("low1", 560.0, 120, "res"), J("low2", 548.0, 60, "res")],
        "pipes": [P("intake", "LAKE", "ps", 120, 16, 0.5),
                  P("main1", "pd", "n1", 2400, 12, 0.5, K=3.0),
                  P("main2", "n1", "n2", 1800, 10, 0.5),
                  P("main3", "n2", "TOWER", 1500, 12, 0.5, K=2.0),
                  P("loop1", "n2", "n3", 1300, 8, 0.15),
                  P("loop2", "n3", "n4", 1600, 8, 0.15),
                  P("loop3", "n4", "n1", 1400, 8, 0.15),
                  P("feedlow", "n4", "lowin", 900, 8, 0.15),
                  P("low", "low1", "low2", 1100, 6, 0.15)],
        "pumps": [{"id": "hs", "start": "ps", "end": "pd", "shutoff_head": 260.0, "coeff": 1.1e-5,
                   "exponent": 1.85}],
        "prvs": [{"id": "dropvalve", "start": "lowin", "end": "low1", "diameter": 6, "setting": 55.0,
                  "minor_loss": 3.0}],
        "controls": [{"link": "hs", "status": "closed", "tank": "TOWER", "above": 27.0},
                     {"link": "hs", "status": "open", "tank": "TOWER", "below": 10.0}],
    }


def tank_drain_orientation():
    """A storage tank that feeds the town through outlet pipes drawn from the tank (the tank is
    their start node) and is refilled through an inlet drawn into it. Pump on/off by level,
    pattern step 2 h with a 1 h hydraulic step, so level events fall inside pattern periods."""
    return {
        "units": "SI", "duration": 24 * 3600, "hydraulic_step": 3600, "pattern_step": 7200,
        "patterns": {"d": [0.55, 0.6, 1.2, 1.5, 1.15, 0.95, 1.0, 1.1, 1.45, 1.3, 0.8, 0.6]},
        "reservoirs": [{"id": "SRC", "head": 25.0}],
        "tanks": [{"id": "ST", "elevation": 52.0, "init_level": 4.2, "min_level": 1.0,
                   "max_level": 8.0, "diameter": 15.0}],
        "junctions": [J("ps", 24.0), J("pd", 24.0), J("a", 30.0, 9.0, "d"), J("b", 26.0, 12.0, "d"),
                      J("c", 21.0, 7.0, "d"), J("e", 18.0, 5.0, "d")],
        "pipes": [P("in", "SRC", "ps", 30, 250, 0.1),
                  P("fill", "pd", "ST", 1400, 200, 0.1, K=2.0),
                  P("out1", "ST", "a", 800, 200, 0.1, K=1.0),
                  P("out2", "ST", "b", 1100, 150, 0.1, K=1.0),
                  P("ab", "a", "b", 500, 100, 0.1),
                  P("bc", "b", "c", 600, 150, 0.1),
                  P("ce", "c", "e", 450, 100, 0.1),
                  P("ae", "a", "e", 1200, 100, 0.1)],
        "pumps": [{"id": "lift", "start": "ps", "end": "pd", "shutoff_head": 62.0, "coeff": 0.0045,
                   "exponent": 2.0}],
        "controls": [{"link": "lift", "status": "closed", "tank": "ST", "above": 7.2},
                     {"link": "lift", "status": "open", "tank": "ST", "below": 2.6}],
    }


def overflow_and_empty():
    """No controls at all. Tank NORTH fills to its top and must then refuse inflow while it
    still feeds its own demand; tank SOUTH drains to its bottom and must stop giving water,
    so its zone is fed from the other side. Both limits are reached mid-step."""
    return {
        "units": "SI", "duration": 16 * 3600, "hydraulic_step": 3600, "pattern_step": 3600,
        "patterns": {"p": [0.6, 0.6, 0.8, 1.0, 1.3, 1.5, 1.4, 1.2]},
        "reservoirs": [{"id": "R", "head": 75.0}],
        "tanks": [{"id": "NORTH", "elevation": 60.0, "init_level": 9.0, "min_level": 0.5,
                   "max_level": 10.3, "diameter": 9.0},
                  {"id": "SOUTH", "elevation": 48.0, "init_level": 2.2, "min_level": 1.0,
                   "max_level": 9.0, "diameter": 7.0}],
        "junctions": [J("m", 40.0, 6.0, "p"), J("n1", 42.0, 3.0, "p"), J("s1", 30.0, 5.0, "p"),
                      J("s2", 28.0, 7.0, "p")],
        "pipes": [P("trunk", "R", "m", 2000, 200, 0.1, K=2.0),
                  P("tn", "m", "NORTH", 700, 150, 0.1),
                  P("nn", "NORTH", "n1", 300, 100, 0.1),
                  P("ms", "m", "s1", 2500, 80, 0.1, K=2.0),
                  P("ss", "SOUTH", "s1", 400, 150, 0.1),
                  P("s12", "s1", "s2", 300, 100, 0.1)],
    }


def timed_controls_offgrid():
    """A district fed by a pump and a gravity main. Timed controls fall between hydraulic steps
    (05:30, 08:30 and 22:15) and the pattern step is 30 min, so clock alignment of the steps and
    the pattern period in force at an off-grid time both matter."""
    return {
        "units": "SI", "duration": 24 * 3600, "hydraulic_step": 3600, "pattern_step": 1800,
        "patterns": {"q": [0.5, 0.5, 0.5, 0.5, 0.55, 0.6, 0.6, 0.65, 0.7, 0.8, 0.9, 1.1, 1.3, 1.4,
                           1.45, 1.4, 1.3, 1.2, 1.1, 1.0, 1.0, 1.05, 1.1, 1.15, 1.2, 1.15, 1.1, 1.0,
                           0.95, 0.9, 0.9, 0.95, 1.0, 1.1, 1.2, 1.35, 1.5, 1.6, 1.55, 1.4, 1.2, 1.0,
                           0.9, 0.8, 0.7, 0.6, 0.55, 0.5]},
        "reservoirs": [{"id": "PLANT", "head": 30.0}, {"id": "HILLRES", "head": 66.0}],
        "tanks": [{"id": "TK", "elevation": 50.0, "init_level": 5.0, "min_level": 0.5,
                   "max_level": 9.5, "diameter": 20.0}],
        "junctions": [J("ps", 29.0), J("pd", 29.0), J("x", 25.0, 14.0, "q"), J("y", 22.0, 10.0, "q"),
                      J("z", 20.0, 8.0, "q")],
        "pipes": [P("suc", "PLANT", "ps", 40, 250, 0.1),
                  P("dis", "pd", "x", 900, 200, 0.1, K=2.0),
                  P("grav", "HILLRES", "y", 3000, 150, 0.2, K=4.0, status="closed"),
                  P("xy", "x", "y", 700, 150, 0.1),
                  P("yz", "y", "z", 500, 150, 0.1),
                  P("xt", "x", "TK", 1200, 200, 0.1, K=1.0),
                  P("tz", "TK", "z", 1500, 150, 0.1)],
        "pumps": [{"id": "pp", "start": "ps", "end": "pd", "shutoff_head": 55.0, "coeff": 0.0035,
                   "exponent": 2.0}],
        "controls": [{"link": "grav", "status": "open", "at_time": 5.5 * 3600},
                     {"link": "pp", "speed": 0.85, "at_time": 8.5 * 3600},
                     {"link": "grav", "status": "closed", "at_time": 22.25 * 3600},
                     {"link": "pp", "speed": 1.0, "at_time": 22.25 * 3600}],
    }


def grid_network(seed=2026):
    """A 7 x 7 looped grid with two tanks, two pumps with level controls, a PRV zone, check
    valves, minor losses and mixed pipe orientation, over 24 h."""
    rng = random.Random(seed)
    nx = ny = 7
    js, pipes = [], []

    def nid(i, k):
        return f"n{i}{k}"

    for i in range(nx):
        for k in range(ny):
            z = 20 + 2.5 * i + 1.5 * k + rng.uniform(-2, 2)
            js.append(J(nid(i, k), round(z, 2), round(rng.uniform(0.5, 3.5), 2),
                        rng.choice(["res", "com"])))
    c = 0
    for i in range(nx):
        for k in range(ny):
            for di, dk in ((1, 0), (0, 1)):
                if i + di < nx and k + dk < ny:
                    if rng.random() < 0.12:
                        continue  # a few missing links keep the grid irregular
                    a, b = nid(i, k), nid(i + di, k + dk)
                    if rng.random() < 0.4:
                        a, b = b, a  # mixed orientation
                    c += 1
                    pipes.append(P(f"g{c}", a, b, round(rng.uniform(150, 400), 1),
                                   rng.choice([100, 150, 150, 200]), rng.choice([0.05, 0.1, 0.25]),
                                   K=rng.choice([0, 0, 0, 1.0, 3.0, 6.0])))
    # make sure the grid is connected: a spanning set along rows and the first column
    have = {(p["start"], p["end"]) for p in pipes} | {(p["end"], p["start"]) for p in pipes}
    for i in range(nx):
        for k in range(ny - 1):
            a, b = nid(i, k), nid(i, k + 1)
            if (a, b) not in have:
                c += 1
                pipes.append(P(f"g{c}", a, b, 250.0, 100, 0.1))
    for i in range(nx - 1):
        a, b = nid(i, 0), nid(i + 1, 0)
        if (a, b) not in have:
            c += 1
            pipes.append(P(f"g{c}", a, b, 250.0, 100, 0.1))

    js += [J("ps1", 15.0), J("pd1", 15.0), J("ps2", 18.0), J("pd2", 18.0), J("zin", 30.0),
           J("z1", 18.0, 4.0, "res"), J("z2", 15.0, 3.0, "res")]
    pipes += [P("src1", "RES1", "ps1", 50, 300, 0.1),
              P("dis1", "pd1", nid(0, 0), 300, 300, 0.1, K=2.0, cv=True),
              P("src2", "RES2", "ps2", 50, 250, 0.1),
              P("dis2", "pd2", nid(0, 6), 300, 250, 0.1, K=2.0),
              P("tA", "TA", nid(6, 6), 500, 250, 0.1, K=1.0),  # tank is the start node
              P("tB", nid(3, 3), "TB", 400, 200, 0.1, K=1.0),
              P("zf", nid(6, 0), "zin", 200, 150, 0.1),
              P("zz", "z1", "z2", 300, 100, 0.1)]
    return {
        "units": "SI", "duration": 24 * 3600, "hydraulic_step": 3600, "pattern_step": 7200,
        "viscosity": 1.31e-6,  # about 10 C
        "patterns": {"res": [0.5, 0.55, 1.1, 1.4, 1.0, 0.85, 0.9, 1.0, 1.35, 1.5, 1.1, 0.7],
                     "com": [0.3, 0.4, 1.2, 1.5, 1.5, 1.4, 1.4, 1.3, 0.8, 0.5, 0.4, 0.3]},
        "reservoirs": [{"id": "RES1", "head": 14.0}, {"id": "RES2", "head": 17.0}],
        "tanks": [{"id": "TA", "elevation": 62.0, "init_level": 4.0, "min_level": 0.8,
                   "max_level": 7.0, "diameter": 16.0},
                  {"id": "TB", "elevation": 58.0, "init_level": 3.0, "min_level": 0.8,
                   "max_level": 6.5, "diameter": 12.0}],
        "junctions": js, "pipes": pipes,
        "pumps": [{"id": "pu1", "start": "ps1", "end": "pd1", "shutoff_head": 70.0, "coeff": 0.006,
                   "exponent": 2.0},
                  {"id": "pu2", "start": "ps2", "end": "pd2", "shutoff_head": 66.0, "coeff": 0.01,
                   "exponent": 1.9, "speed": 0.9}],
        "prvs": [{"id": "zprv", "start": "zin", "end": "z1", "diameter": 150, "setting": 32.0,
                  "minor_loss": 3.0}],
        "controls": [{"link": "pu1", "status": "closed", "tank": "TA", "above": 6.2},
                     {"link": "pu1", "status": "open", "tank": "TA", "below": 2.5},
                     {"link": "pu2", "status": "closed", "tank": "TB", "above": 5.8},
                     {"link": "pu2", "status": "open", "tank": "TB", "below": 2.0}],
    }


def us_hillside_boosters():
    """One snapshot in US units. Two boosters in parallel push water up to a hillside zone;
    the second runs on a drive at 85 % speed, where its shutoff head is below the lift, so it
    has to be found shut. Old cast-iron mains (roughness in millifeet) carry most of the loss."""
    return {
        "units": "US", "viscosity": 1.1e-5,
        "reservoirs": [{"id": "CLEARWELL", "head": 402.0}],
        "tanks": [{"id": "HILLTANK", "elevation": 560.0, "init_level": 22.0, "min_level": 4.0,
                   "max_level": 32.0, "diameter": 55.0}],
        "junctions": [J("suct", 398.0), J("d1", 398.0), J("d2", 398.0), J("hdr", 398.0),
                      J("h1", 470.0, 260.0), J("h2", 495.0, 340.0), J("h3", 520.0, 180.0),
                      J("h4", 505.0, 150.0)],
        "pipes": [P("suction", "CLEARWELL", "suct", 80, 20, 0.85),
                  P("dd1", "d1", "hdr", 25, 12, 0.85, K=2.5),
                  P("dd2", "d2", "hdr", 25, 10, 0.85, K=2.5),
                  P("tr1", "hdr", "h1", 3200, 16, 0.85, K=4.0),
                  P("tr2", "h1", "h2", 2100, 12, 0.85),
                  P("tr3", "h2", "HILLTANK", 1800, 12, 0.85, K=2.0),
                  P("lp1", "h2", "h3", 1500, 8, 0.85),
                  P("lp2", "h3", "h4", 900, 8, 0.85),
                  P("lp3", "h4", "h1", 1700, 8, 0.85)],
        "pumps": [{"id": "duty", "start": "suct", "end": "d1", "shutoff_head": 240.0, "coeff": 2.2e-5,
                   "exponent": 1.9},
                  {"id": "assist", "start": "suct", "end": "d2", "shutoff_head": 235.0, "coeff": 3.0e-5,
                   "exponent": 1.9, "speed": 0.85}],
    }


CASE_BUILDERS = [reverse_flow_minor_losses, warm_water_small_bore, glycol_cooling_loop,
                 vfd_booster_station, pressure_zones_prv, us_customary_town, tank_drain_orientation,
                 overflow_and_empty, timed_controls_offgrid, us_hillside_boosters, grid_network]


# --------------------------------------------------------------------------- census


def census(case, result):
    net = netcheck.Net(case)
    regimes, closed, prv = Counter(), Counter(), Counter()
    events = 0
    for s in result["snapshots"]:
        t = s["time"]
        if abs(t / net.hstep - round(t / net.hstep)) > 1e-6:
            events += 1
        for lid, lk in net.links.items():
            q = s["links"][lid]["flow"] * net.u["flow"]
            st = s["links"][lid]["status"]
            if lk["kind"] == "pipe" and q:
                re = abs(q) / (math.pi * lk["D"] ** 2 / 4) * lk["D"] / net.nu
                regimes["lam" if re <= 2000 else "trans" if re < 4000 else "turb"] += 1
                if q < 0 and lk["K"]:
                    regimes["rev+K"] += 1
            if st == "closed":
                closed[lk["kind"]] += 1
            if lk["kind"] == "prv":
                prv[st] += 1
    return (f"{len(result['snapshots'])} snaps, {events} off-grid | pipes {dict(regimes)} | "
            f"closed {dict(closed)} | prv {dict(prv)}")


def run_reference(case_path: Path, out: Path):
    sol = ROOT / "solution"
    return subprocess.run([sys.executable, "-m", "netsim", str(case_path), "-o", str(out)],
                          cwd=sol, capture_output=True, text=True)


def main() -> int:
    CASES.mkdir(parents=True, exist_ok=True)
    bad = 0
    for build in CASE_BUILDERS:
        name = build.__name__ if build is not grid_network else "grid_49_nodes"
        case = build()
        path = CASES / f"{name}.json"
        path.write_text(json.dumps(case, indent=1) + "\n")
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "r.json"
            proc = run_reference(path, out)
            if proc.returncode:
                print(f"{name:28s} REFERENCE FAILED: {proc.stderr.strip()}")
                bad += 1
                continue
            res = json.loads(out.read_text())
            try:
                netcheck.check(case, res)
                ok = "ok"
            except netcheck.Failure as e:
                ok = f"CHECK FAILED: {e}"
                bad += 1
            print(f"{name:28s} {ok:4s} {census(case, res)}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
