"""Independent checker for netsim results.

It does not run a simulator of its own and stores no expected answers. For
every snapshot it checks that the reported heads and flows satisfy the
equations in SPEC.md (continuity, the head law of every link, the status
rules) and, between snapshots, that the clock, the controls and the tank
levels advanced as the specification says, using the flows the program itself
reported. Any set of numbers that passes is a correct simulation.
"""

from __future__ import annotations

import math

G = 9.80665
FOOT = 0.3048
INCH = 0.0254
GALLON = 3.785411784e-3
PSI = 0.70307

# input unit -> SI factors: flow, length, diameter, roughness, head, pressure, tank diameter, viscosity
UNITS = {
    "SI": dict(flow=1e-3, length=1.0, diameter=1e-3, roughness=1e-3, head=1.0, pressure=1.0,
               tank=1.0, nu=1.0),
    "US": dict(flow=GALLON / 60, length=FOOT, diameter=INCH, roughness=1e-3 * FOOT, head=FOOT,
               pressure=PSI, tank=FOOT, nu=FOOT * FOOT),
}

# acceptance tolerances (SI)
TOL_Q = 1e-7  # m^3/s = 0.1 mL/s
TOL_H = 1e-4  # m
TOL_LEVEL = 1e-5  # m
TOL_TIME = 1e-2  # s
TOL_REL = 1e-9  # relative slack on reported demands and pressures

# definitions from the specification
SPEC_LEVEL = 1e-6
SPEC_TIME = 1e-6


class Failure(AssertionError):
    pass


def require(cond, msg):
    if not cond:
        raise Failure(msg)


# --------------------------------------------------------------------------- physics


def colebrook(re, rel):
    """Colebrook-White by bisection on x = 1/sqrt(f); slow but has nothing to go wrong."""
    lo, hi = 0.5, 40.0  # f between 6e-4 and 4

    def r(x):
        return x + 2.0 * math.log10(rel / 3.7 + 2.51 * x / re)

    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if r(mid) > 0:
            hi = mid
        else:
            lo = mid
        if hi - lo < 1e-15:
            break
    x = 0.5 * (lo + hi)
    return 1.0 / (x * x)


def friction(re, rel):
    if re <= 2000.0:
        return 64.0 / re
    if re >= 4000.0:
        return colebrook(re, rel)
    f2, f4 = 64.0 / 2000.0, colebrook(4000.0, rel)
    return f2 + (f4 - f2) * (re - 2000.0) / 2000.0


def pipe_loss(p, q, nu):
    if q == 0.0:
        return 0.0
    area = math.pi * p["D"] ** 2 / 4
    v = q / area
    re = abs(v) * p["D"] / nu
    f = friction(re, p["eps"] / p["D"])
    return (f * p["L"] / p["D"] + p["K"]) * v * abs(v) / (2 * G)


def prv_loss(v, q):
    area = math.pi * v["D"] ** 2 / 4
    vel = q / area
    return v["K"] * vel * abs(vel) / (2 * G)


def pump_gain(p, q, s):
    # q >= 0 only
    return s * s * p["h0"] - p["r"] * s ** (2 - p["n"]) * q ** p["n"]


# --------------------------------------------------------------------------- input


class Net:
    def __init__(self, d):
        u = UNITS[d.get("units", "SI")]
        self.unit_name = d.get("units", "SI")
        self.u = u
        self.nu = d["viscosity"] * u["nu"] if "viscosity" in d else 1.0e-6
        self.duration = float(d.get("duration", 0))
        self.hstep = float(d.get("hydraulic_step", 3600))
        self.pstep = float(d.get("pattern_step", 3600))
        self.patterns = {k: [float(x) for x in v] for k, v in d.get("patterns", {}).items()}
        self.junctions = {j["id"]: dict(z=j["elevation"] * u["head"], d=j.get("demand", 0) * u["flow"],
                                        pat=j.get("pattern")) for j in d.get("junctions", [])}
        self.reservoirs = {r["id"]: r["head"] * u["head"] for r in d.get("reservoirs", [])}
        self.tanks = {}
        for t in d.get("tanks", []):
            self.tanks[t["id"]] = dict(z=t["elevation"] * u["head"], init=t["init_level"] * u["head"],
                                       lo=t["min_level"] * u["head"], hi=t["max_level"] * u["head"],
                                       A=math.pi * (t["diameter"] * u["tank"]) ** 2 / 4)
        self.links = {}
        for p in d.get("pipes", []):
            self.links[p["id"]] = dict(kind="pipe", s=p["start"], e=p["end"], L=p["length"] * u["length"],
                                       D=p["diameter"] * u["diameter"], eps=p["roughness"] * u["roughness"],
                                       K=p.get("minor_loss", 0), cv=bool(p.get("check_valve", False)),
                                       status=p.get("status", "open"))
        for p in d.get("pumps", []):
            n = p["exponent"]
            self.links[p["id"]] = dict(kind="pump", s=p["start"], e=p["end"], h0=p["shutoff_head"] * u["head"],
                                       r=p["coeff"] * u["head"] / u["flow"] ** n, n=n,
                                       speed=p.get("speed", 1.0), status=p.get("status", "open"))
        for v in d.get("prvs", []):
            self.links[v["id"]] = dict(kind="prv", s=v["start"], e=v["end"], D=v["diameter"] * u["diameter"],
                                       p=v["setting"] * u["pressure"], K=v["minor_loss"])
        self.controls = []
        for c in d.get("controls", []):
            c = dict(c)
            for key in ("above", "below"):
                if key in c:
                    c[key] = c[key] * u["head"]
            self.controls.append(c)
        self.nodes = set(self.junctions) | set(self.reservoirs) | set(self.tanks)

    def node_z(self, n):
        if n in self.junctions:
            return self.junctions[n]["z"]
        return self.tanks[n]["z"]

    def demand(self, jid, t):
        j = self.junctions[jid]
        if j["pat"] is None:
            return j["d"]
        m = self.patterns[j["pat"]]
        return j["d"] * m[math.floor((t + SPEC_TIME) / self.pstep) % len(m)]

    def tank_inflow(self, tid, flows):
        q = 0.0
        for lid, lk in self.links.items():
            if lk["e"] == tid:
                q += flows[lid]
            elif lk["s"] == tid:
                q -= flows[lid]
        return q


# --------------------------------------------------------------------------- one snapshot


def check_snapshot(net, t, heads, flows, levels, cmd, speeds):
    where = f"t = {t:g} s"

    # continuity
    for jid in net.junctions:
        bal = -net.demand(jid, t)
        for lid, lk in net.links.items():
            if lk["e"] == jid:
                bal += flows[lid]
            elif lk["s"] == jid:
                bal -= flows[lid]
        require(abs(bal) <= TOL_Q, f"{where}: continuity fails at junction {jid} by {bal * 1e3:.3g} L/s")

    full = {k for k, tk in net.tanks.items() if levels[k] >= tk["hi"] - SPEC_LEVEL}
    empty = {k for k, tk in net.tanks.items() if levels[k] <= tk["lo"] + SPEC_LEVEL}

    def drive(lid):
        lk = net.links[lid]
        d = heads[lk["s"]] - heads[lk["e"]]
        if lk["kind"] == "pump":
            d += speeds[lid] ** 2 * lk["h0"]
        return d

    def tank_blocks(lid):
        """True if a full or empty tank at either end may hold this link at zero flow."""
        lk = net.links[lid]
        for end, sign in ((lk["e"], 1.0), (lk["s"], -1.0)):
            if end in full and sign * drive(lid) >= -TOL_H:
                return True
            if end in empty and -sign * drive(lid) >= -TOL_H:
                return True
        return False

    for lid, lk in net.links.items():
        q = flows[lid]
        hs, he = heads[lk["s"]], heads[lk["e"]]
        w = f"{where}: link {lid}"

        # a full tank takes no inflow, an empty tank gives no outflow
        for end, sign in ((lk["e"], 1.0), (lk["s"], -1.0)):
            if end in full:
                require(sign * q <= TOL_Q, f"{w} fills tank {end}, which is full")
            if end in empty:
                require(-sign * q <= TOL_Q, f"{w} drains tank {end}, which is empty")

        if lk["kind"] == "pipe":
            if cmd[lid] == "closed":
                require(abs(q) <= TOL_Q, f"{w} is closed by its status or a control but carries {q * 1e3:.4g} L/s")
                continue
            if lk["cv"]:
                require(q >= -TOL_Q, f"{w} has a check valve but carries reverse flow {q * 1e3:.4g} L/s")
            if abs(q) <= TOL_Q and ((lk["cv"] and he >= hs - TOL_H) or tank_blocks(lid)):
                continue  # legitimately shut
            r = hs - he - pipe_loss(lk, q, net.nu)
            require(abs(r) <= TOL_H, f"{w}: head drop {hs - he:.6f} m does not match the pipe law "
                                     f"({hs - he - r:.6f} m at {q * 1e3:.5g} L/s)")
        elif lk["kind"] == "pump":
            s = speeds[lid]
            if cmd[lid] == "closed" or s == 0.0:
                require(abs(q) <= TOL_Q, f"{w} is off but carries {q * 1e3:.4g} L/s")
                continue
            require(q >= -TOL_Q, f"{w} runs backwards ({q * 1e3:.4g} L/s)")
            if abs(q) <= TOL_Q and (he - hs >= s * s * lk["h0"] - TOL_H or tank_blocks(lid)):
                continue
            r = he - hs - pump_gain(lk, max(q, 0.0), s)
            require(abs(r) <= TOL_H, f"{w}: head rise {he - hs:.6f} m does not match the pump curve "
                                     f"({he - hs - r:.6f} m at {q * 1e3:.5g} L/s, speed {s:g})")
        else:  # PRV
            target = net.node_z(lk["e"]) + lk["p"]
            require(q >= -TOL_Q, f"{w}: PRV carries reverse flow {q * 1e3:.4g} L/s")
            loss = prv_loss(lk, max(q, 0.0))
            active = abs(he - target) <= TOL_H and hs - he >= loss - TOL_H
            opened = abs(hs - he - loss) <= TOL_H and he <= target + TOL_H
            closed = abs(q) <= TOL_Q and (he >= hs - TOL_H or he >= target - TOL_H)
            require(active or opened or closed,
                    f"{w}: PRV is in no valid state (upstream {hs:.4f} m, downstream {he:.4f} m, "
                    f"downstream target {target:.4f} m, flow {q * 1e3:.5g} L/s)")


# --------------------------------------------------------------------------- time stepping


def next_multiple(t, step):
    return (math.floor((t + SPEC_TIME) / step) + 1) * step


def expected_next_time(net, t, flows, levels):
    cands = [net.duration, next_multiple(t, net.hstep), next_multiple(t, net.pstep)]
    cands += [c["at_time"] for c in net.controls if "at_time" in c and c["at_time"] > t + SPEC_TIME]
    for tid, tk in net.tanks.items():
        rate = net.tank_inflow(tid, flows) / tk["A"]
        if abs(rate) < 1e-15:
            continue
        marks = [tk["lo"], tk["hi"]] + [c.get("above", c.get("below")) for c in net.controls
                                         if c.get("tank") == tid]
        for v in marks:
            if (rate > 0 and v > levels[tid] + SPEC_LEVEL) or (rate < 0 and v < levels[tid] - SPEC_LEVEL):
                cands.append(t + (v - levels[tid]) / rate)
    return min(cands)


def apply_controls(net, t, levels, cmd, speeds):
    for c in net.controls:
        if "at_time" in c:
            fire = abs(t - c["at_time"]) <= SPEC_TIME
        elif "above" in c:
            fire = levels[c["tank"]] >= c["above"] - SPEC_LEVEL
        else:
            fire = levels[c["tank"]] <= c["below"] + SPEC_LEVEL
        if fire:
            if "status" in c:
                cmd[c["link"]] = c["status"]
            if "speed" in c:
                speeds[c["link"]] = c["speed"]


def check(case: dict, result: dict, max_snapshots: int = 20000) -> int:
    """Raises Failure on the first problem; returns the number of snapshots checked."""
    net = Net(case)
    u = net.u
    require(isinstance(result, dict) and result.get("units") == net.unit_name,
            f"results must say \"units\": \"{net.unit_name}\"")
    snaps = result.get("snapshots")
    require(isinstance(snaps, list) and snaps, "results must have a non-empty list of snapshots")
    require(len(snaps) <= max_snapshots, f"{len(snaps)} snapshots is far more than the time steps need")

    cmd = {lid: lk["status"] for lid, lk in net.links.items() if lk["kind"] != "prv"}
    speeds = {lid: float(lk["speed"]) for lid, lk in net.links.items() if lk["kind"] == "pump"}
    levels = {tid: tk["init"] for tid, tk in net.tanks.items()}
    prev = None

    for k, snap in enumerate(snaps):
        t = snap.get("time")
        require(isinstance(t, (int, float)), f"snapshot {k} has no time")
        nodes, links = snap.get("nodes", {}), snap.get("links", {})
        require(set(nodes) == net.nodes, f"snapshot {k} (t = {t:g} s) must list every node exactly once")
        require(set(links) == set(net.links), f"snapshot {k} (t = {t:g} s) must list every link exactly once")

        if prev is None:
            require(abs(t) <= TOL_TIME, "the first snapshot must be at t = 0")
        else:
            t0, flows0, levels0 = prev
            exp_t = expected_next_time(net, t0, flows0, levels0)
            require(abs(t - exp_t) <= TOL_TIME,
                    f"snapshot {k}: time {t:.4f} s, but after the snapshot at {t0:.4f} s the next one "
                    f"is due at {exp_t:.4f} s")
            for tid, tk in net.tanks.items():
                lvl = levels0[tid] + net.tank_inflow(tid, flows0) * (t - t0) / tk["A"]
                lvl = min(max(lvl, tk["lo"]), tk["hi"])
                rep = nodes[tid].get("level", float("nan")) * u["head"]
                require(abs(rep - lvl) <= TOL_LEVEL,
                        f"t = {t:g} s: tank {tid} level {rep:.6f} m, expected {lvl:.6f} m "
                        f"from the flows at t = {t0:g} s")

        for tid in net.tanks:
            levels[tid] = nodes[tid]["level"] * u["head"]
        apply_controls(net, t, levels, cmd, speeds)

        heads = {}
        for n in net.nodes:
            h = nodes[n].get("head")
            require(isinstance(h, (int, float)) and math.isfinite(h), f"t = {t:g} s: node {n} has no head")
            heads[n] = h * u["head"]
        for rid, h in net.reservoirs.items():
            require(abs(heads[rid] - h) <= TOL_H, f"t = {t:g} s: reservoir {rid} head changed")
        for tid, tk in net.tanks.items():
            require(abs(heads[tid] - (tk["z"] + levels[tid])) <= TOL_H,
                    f"t = {t:g} s: tank {tid} head is not elevation + level")
        for jid, j in net.junctions.items():
            dem = nodes[jid].get("demand")
            exp = net.demand(jid, t)
            require(isinstance(dem, (int, float)) and abs(dem * u["flow"] - exp) <= TOL_Q * 1e-2 + TOL_REL * abs(exp),
                    f"t = {t:g} s: junction {jid} demand {dem} is not the patterned demand "
                    f"{exp / u['flow']:.6g}")
            pr = nodes[jid].get("pressure")
            exp_p = (heads[jid] - j["z"]) / u["pressure"]
            require(isinstance(pr, (int, float)) and abs(pr - exp_p) <= TOL_H / u["pressure"],
                    f"t = {t:g} s: junction {jid} pressure {pr} does not match its head ({exp_p:.6f})")

        flows = {}
        for lid in net.links:
            q = links[lid].get("flow")
            require(isinstance(q, (int, float)) and math.isfinite(q), f"t = {t:g} s: link {lid} has no flow")
            flows[lid] = q * u["flow"]
            st = links[lid].get("status")
            kind = net.links[lid]["kind"]
            allowed = ("open", "closed", "active") if kind == "prv" else ("open", "closed")
            require(st in allowed, f"t = {t:g} s: link {lid} status {st!r} is not one of {allowed}")
            require(not (st == "closed" and abs(flows[lid]) > TOL_Q),
                    f"t = {t:g} s: link {lid} is reported closed but carries flow")

        check_snapshot(net, t, heads, flows, levels, cmd, speeds)
        prev = (t, flows, dict(levels))

    require(abs(prev[0] - net.duration) <= TOL_TIME,
            f"the last snapshot is at {prev[0]:g} s, the simulation must run to {net.duration:g} s")
    return len(snaps)
