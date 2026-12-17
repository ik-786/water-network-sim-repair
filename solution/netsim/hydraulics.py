"""Steady-state hydraulics of one snapshot.

Unknowns are the heads at junctions and the flows in links that are not
closed. Equations are continuity at every junction and one head equation per
link. They are solved with Newton's method and a backtracking line search for
a fixed set of link states (check valves, pumps, PRVs, links blocked by a full
or empty tank). The states are then checked against the solution and the
system is solved again until no state changes. See docs/SPEC.md, sections
"Head loss" to "Status rules".
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from .model import Network, Pipe, PRV, Pump
from .units import G

RE_LAMINAR = 2000.0
RE_TURBULENT = 4000.0

TOL_Q = 1.0e-9  # m^3/s, flow below which a link is treated as carrying no flow in status checks
TOL_H = 1.0e-6  # m, head margin in status checks
LEVEL_TOL = 1.0e-6  # m, a tank within this of a limit is at the limit

MAX_NEWTON = 100
MAX_TRIALS = 60


class HydraulicError(RuntimeError):
    """The snapshot could not be solved."""


# --------------------------------------------------------------------------- friction


def swamee_jain(re: float, rel_rough: float) -> float:
    """Explicit approximation of Colebrook-White. Used only as a starting value."""
    return 0.25 / math.log10(rel_rough / 3.7 + 5.74 / re ** 0.9) ** 2


def colebrook(re: float, rel_rough: float) -> float:
    """Darcy friction factor from the Colebrook-White equation, solved by Newton on 1/sqrt(f)."""
    x = 1.0 / math.sqrt(swamee_jain(re, rel_rough))
    for _ in range(50):
        a = rel_rough / 3.7 + 2.51 * x / re
        fx = x + 2.0 * math.log10(a)
        dfx = 1.0 + 2.0 / (math.log(10.0) * a) * 2.51 / re
        dx = fx / dfx
        x -= dx
        if abs(dx) <= 1e-15 * x:
            break
    return 1.0 / (x * x)


def friction_factor(re: float, rel_rough: float) -> float:
    if re <= RE_LAMINAR:
        return 64.0 / re
    if re >= RE_TURBULENT:
        return colebrook(re, rel_rough)
    # transition: straight line in Re between the laminar value at 2000
    # and the Colebrook value at 4000
    f_lo = 64.0 / RE_LAMINAR
    f_hi = colebrook(RE_TURBULENT, rel_rough)
    return f_lo + (re - RE_LAMINAR) / (RE_TURBULENT - RE_LAMINAR) * (f_hi - f_lo)


# --------------------------------------------------------------------------- link laws


def pipe_headloss(pipe: Pipe, q: float, nu: float) -> tuple[float, float]:
    """Head loss from start to end for flow q (m^3/s, positive start -> end) and its derivative."""
    area = pipe.area
    d = pipe.diameter
    # slope of the laminar friction loss, also the derivative at q = 0
    lam_slope = 32.0 * nu * pipe.length / (G * d * d * area)
    if q == 0.0:
        return 0.0, lam_slope
    v = q / area
    re = abs(v) * d / nu
    rel = pipe.roughness / d
    f = friction_factor(re, rel)
    vh = v * abs(v) / (2.0 * G)  # signed velocity head
    hf = f * pipe.length / d * vh
    hm = pipe.minor_loss * vh
    if re <= RE_LAMINAR:
        dhf = lam_slope
    else:
        # hf ~ f(Re) q|q| with Re ~ |q|: dhf/dq = hf/q (2 + dln f / dln Re)
        eps = 1e-6
        dlnf = math.log(friction_factor(re * (1 + eps), rel) / f) / math.log1p(eps)
        dhf = hf / q * (2.0 + dlnf)
    dhm = pipe.minor_loss * abs(v) / (G * area)
    return hf + hm, dhf + dhm


def prv_open_headloss(prv: PRV, q: float) -> tuple[float, float]:
    """Loss across a fully open PRV: minor loss on its own diameter."""
    v = q / prv.area
    h = prv.minor_loss * v * abs(v) / (2.0 * G)
    dh = prv.minor_loss * abs(v) / (G * prv.area)
    return h, dh


def shutoff_head(pump: Pump, speed: float) -> float:
    return speed * speed * pump.shutoff_head


def pump_gain(pump: Pump, q: float, speed: float) -> tuple[float, float]:
    """Head added by the pump at flow q and its derivative (affinity laws for speed)."""
    h0 = speed * speed * pump.shutoff_head
    k = pump.coeff * speed ** (2.0 - pump.exponent)
    aq = abs(q)
    gain = h0 - k * aq ** (pump.exponent - 1.0) * q
    dgain = -k * pump.exponent * aq ** (pump.exponent - 1.0)
    return gain, dgain


# --------------------------------------------------------------------------- solver


@dataclass
class Snapshot:
    heads: dict[str, float]  # m, every node
    flows: dict[str, float]  # m^3/s, every link
    status: dict[str, str]  # "open", "closed" or (PRVs only) "active"


class Solver:
    """Solves snapshots of one network. Keeps the last solution as a starting point."""

    def __init__(self, net: Network) -> None:
        self.net = net
        self.nu = net.viscosity
        self.jidx = {jid: i for i, jid in enumerate(net.junctions)}
        self.links = list(net.links())
        # link states that the status rules change
        self.cv_closed = {p.id: False for p in net.pipes.values() if p.check_valve}
        self.pump_closed = {p.id: False for p in net.pumps.values()}
        self.prv_state = {v.id: "active" for v in net.prvs.values()}
        self.blocked = {lk.id: False for lk in self.links}
        self.heads: dict[str, float] = {}
        self.flows: dict[str, float] = {}

    # ----------------------------------------------------------------- helpers

    def _fixed_heads(self, levels: dict[str, float]) -> dict[str, float]:
        h = {r.id: r.head for r in self.net.reservoirs.values()}
        for t in self.net.tanks.values():
            h[t.id] = t.elevation + levels[t.id]
        return h

    def _prv_target(self, prv: PRV) -> float:
        """Head that a regulating PRV holds at its downstream node."""
        return self.net.junctions[prv.end].elevation + prv.setting

    def _commanded_closed(self, link, cmd: dict[str, str], speeds: dict[str, float]) -> bool:
        if isinstance(link, PRV):
            return False
        if cmd[link.id] == "closed":
            return True
        return isinstance(link, Pump) and speeds[link.id] == 0.0

    def _mode(self, link, cmd, speeds) -> str:
        if self._commanded_closed(link, cmd, speeds) or self.blocked[link.id]:
            return "closed"
        if isinstance(link, Pipe):
            return "closed" if self.cv_closed.get(link.id, False) else "open"
        if isinstance(link, Pump):
            return "closed" if self.pump_closed[link.id] else "open"
        return self.prv_state[link.id]  # active, open or closed

    def _link_law(self, link, q: float, speeds) -> tuple[float, float]:
        """Head drop start -> end that the link causes, and its derivative."""
        if isinstance(link, Pipe):
            return pipe_headloss(link, q, self.nu)
        if isinstance(link, Pump):
            g, dg = pump_gain(link, q, speeds[link.id])
            return -g, -dg
        return prv_open_headloss(link, q)

    # ----------------------------------------------------------------- newton

    def _newton(self, modes, fixed, demands, speeds):
        net = self.net
        jids = list(net.junctions)
        nj = len(jids)
        live = [lk for lk in self.links if modes[lk.id] != "closed"]
        n = nj + len(live)

        x = np.empty(n)
        if fixed:
            guess = sum(fixed.values()) / len(fixed)
        else:
            guess = 0.0
        for i, jid in enumerate(jids):
            x[i] = self.heads.get(jid, guess)
        for k, lk in enumerate(live):
            q = self.flows.get(lk.id, 0.0)
            if q == 0.0:
                area = lk.area if hasattr(lk, "area") else 0.01
                q = 0.1 * area  # 0.1 m/s
            x[nj + k] = q

        def evaluate(x, jac=True):
            heads = dict(fixed)
            for i, jid in enumerate(jids):
                heads[jid] = x[i]
            F = np.zeros(n)
            J = np.zeros((n, n)) if jac else None
            for i, jid in enumerate(jids):
                F[i] = -demands[jid]
            for k, lk in enumerate(live):
                col = nj + k
                q = x[col]
                si = self.jidx.get(lk.start)
                ei = self.jidx.get(lk.end)
                if si is not None:
                    F[si] -= q
                    if jac:
                        J[si, col] -= 1.0
                if ei is not None:
                    F[ei] += q
                    if jac:
                        J[ei, col] += 1.0
                row = nj + k
                if modes[lk.id] == "active":
                    F[row] = heads[lk.end] - self._prv_target(lk)
                    if jac:
                        J[row, ei] = 1.0
                    continue
                h, dh = self._link_law(lk, q, speeds)
                F[row] = heads[lk.start] - heads[lk.end] - h
                if jac:
                    if si is not None:
                        J[row, si] = 1.0
                    if ei is not None:
                        J[row, ei] = -1.0
                    if abs(dh) < 1e-8:
                        dh = math.copysign(1e-8, dh) if dh else 1e-8
                    J[row, col] = -dh
            return F, J, heads

        scale = np.ones(n)
        scale[:nj] = 1.0e3  # continuity in L/s for the merit function

        for _ in range(MAX_NEWTON):
            F, J, heads = evaluate(x)
            if (nj == 0 or np.max(np.abs(F[:nj])) < 1e-11) and (n == nj or np.max(np.abs(F[nj:])) < 1e-10):
                break
            try:
                dx = np.linalg.solve(J, -F)
            except np.linalg.LinAlgError:
                raise HydraulicError("the system is singular: part of the network is cut off "
                                     "from every reservoir and tank") from None
            if not np.all(np.isfinite(dx)):
                raise HydraulicError("the system is singular")
            merit = np.linalg.norm(F * scale)
            step = 1.0
            for _ in range(40):
                xn = x + step * dx
                Fn, _, _ = evaluate(xn, jac=False)
                if np.linalg.norm(Fn * scale) < (1.0 - 1e-4 * step) * merit:
                    break
                step *= 0.5
            x = xn
        else:
            raise HydraulicError("Newton iterations did not converge")

        flows = {lk.id: 0.0 for lk in self.links}
        for k, lk in enumerate(live):
            flows[lk.id] = float(x[nj + k])
        return {k: float(v) for k, v in heads.items()}, flows

    # ----------------------------------------------------------------- status rules

    def _drive(self, link, heads, speeds) -> float:
        """Head that would push flow start -> end through the link if it carried none."""
        d = heads[link.start] - heads[link.end]
        if isinstance(link, Pump):
            d += shutoff_head(link, speeds[link.id])
        return d

    def _update_states(self, heads, flows, cmd, speeds, levels) -> bool:
        net = self.net
        changed = False

        for pid in self.cv_closed:
            p = net.pipes[pid]
            if cmd[pid] == "closed" or self.blocked[pid]:
                continue
            q = flows[pid]
            if not self.cv_closed[pid] and q < -TOL_Q:
                self.cv_closed[pid] = changed = True
            elif self.cv_closed[pid] and heads[p.start] - heads[p.end] > TOL_H:
                self.cv_closed[pid] = False
                changed = True

        for pid, pump in net.pumps.items():
            if self._commanded_closed(pump, cmd, speeds) or self.blocked[pid]:
                continue
            q = flows[pid]
            lift = heads[pump.end] - heads[pump.start]
            if not self.pump_closed[pid] and q < -TOL_Q:
                self.pump_closed[pid] = changed = True
            elif self.pump_closed[pid] and lift < shutoff_head(pump, speeds[pid]) - TOL_H:
                self.pump_closed[pid] = False
                changed = True

        for vid, v in net.prvs.items():
            state = self.prv_state[vid]
            q = flows[vid]
            hu, hd = heads[v.start], heads[v.end]
            target = self._prv_target(v)
            new = state
            if state == "active":
                if q < -TOL_Q:
                    new = "closed"
                elif hu - hd < prv_open_headloss(v, q)[0] - TOL_H:
                    new = "open"
            elif state == "open":
                if q < -TOL_Q:
                    new = "closed"
                elif hd > target + TOL_H:
                    new = "active"
            else:
                if hu > hd + TOL_H and hd < target - TOL_H:
                    new = "active" if hu > target else "open"
            if new != state:
                self.prv_state[vid] = new
                changed = True

        for t in net.tanks.values():
            full = levels[t.id] >= t.max_level - LEVEL_TOL
            empty = levels[t.id] <= t.min_level + LEVEL_TOL
            for lk in self.links:
                if t.id not in (lk.start, lk.end) or self._commanded_closed(lk, cmd, speeds):
                    continue
                sign = 1.0 if lk.end == t.id else -1.0  # +1: positive flow fills the tank
                if not (full or empty):
                    if self.blocked[lk.id]:
                        self.blocked[lk.id] = False
                        changed = True
                    continue
                # full: no flow into the tank, empty: no flow out of it
                into = sign if full else -sign
                if not self.blocked[lk.id]:
                    if into * flows[lk.id] > TOL_Q:
                        self.blocked[lk.id] = changed = True
                elif into * self._drive(lk, heads, speeds) < -TOL_H:
                    self.blocked[lk.id] = False
                    changed = True
        return changed

    # ----------------------------------------------------------------- public

    def solve(self, cmd: dict[str, str], speeds: dict[str, float], levels: dict[str, float],
              demands: dict[str, float]) -> Snapshot:
        fixed = self._fixed_heads(levels)
        # a tank that has left its limit releases the links it blocked
        for t in self.net.tanks.values():
            if t.min_level + LEVEL_TOL < levels[t.id] < t.max_level - LEVEL_TOL:
                for lk in self.links:
                    if t.id in (lk.start, lk.end):
                        self.blocked[lk.id] = False
        for _ in range(MAX_TRIALS):
            modes = {lk.id: self._mode(lk, cmd, speeds) for lk in self.links}
            heads, flows = self._newton(modes, fixed, demands, speeds)
            self.heads, self.flows = heads, flows
            if not self._update_states(heads, flows, cmd, speeds, levels):
                break
        else:
            raise HydraulicError(f"link status checks did not settle after {MAX_TRIALS} trials")
        status = {}
        for lk in self.links:
            mode = modes[lk.id]
            status[lk.id] = mode if isinstance(lk, PRV) and mode != "closed" else (
                "closed" if mode == "closed" else "open")
        return Snapshot(heads, flows, status)
