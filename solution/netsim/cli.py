"""Command line: python -m netsim <network.json> -o <results.json>"""

from __future__ import annotations

import argparse
import json
import sys

from . import __version__
from .hydraulics import HydraulicError
from .model import InputError, load
from .simulation import Simulation


def results(net, run) -> dict:
    u = net.units
    snaps = []
    for t, levels, demands, snap in run:
        nodes = {}
        for j in net.junctions.values():
            h = snap.heads[j.id]
            nodes[j.id] = {"head": h / u.head, "pressure": (h - j.elevation) / u.pressure,
                           "demand": demands[j.id] / u.flow}
        for r in net.reservoirs.values():
            nodes[r.id] = {"head": r.head / u.head}
        for tk in net.tanks.values():
            nodes[tk.id] = {"head": snap.heads[tk.id] / u.head, "level": levels[tk.id] / u.head}
        links = {lk.id: {"flow": snap.flows[lk.id] / u.flow, "status": snap.status[lk.id]}
                 for lk in net.links()}
        snaps.append({"time": t, "nodes": nodes, "links": links})
    return {"units": u.name, "snapshots": snaps}


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="netsim", description="Water distribution network simulator")
    p.add_argument("network", help="network description (JSON)")
    p.add_argument("-o", "--output", required=True, help="where to write the results (JSON)")
    p.add_argument("--version", action="version", version=f"netsim {__version__}")
    a = p.parse_args(argv)
    try:
        with open(a.network) as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        print(f"netsim: error: cannot read {a.network}: {e}", file=sys.stderr)
        return 1
    try:
        net = load(data)
        run = Simulation(net).run()
    except (InputError, HydraulicError) as e:
        print(f"netsim: error: {e}", file=sys.stderr)
        return 1
    with open(a.output, "w") as f:
        json.dump(results(net, run), f, indent=1)
    return 0
