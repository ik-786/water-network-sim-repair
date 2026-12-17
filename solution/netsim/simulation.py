"""Extended-period simulation: demand patterns, controls, tanks and time steps.

See docs/SPEC.md, section "Extended-period simulation".
"""

from __future__ import annotations

import math

from .hydraulics import LEVEL_TOL, Solver
from .model import Network

TIME_TOL = 1.0e-6  # s


def pattern_multiplier(net: Network, pattern: str | None, t: float) -> float:
    if pattern is None:
        return 1.0
    mults = net.patterns[pattern]
    period = math.floor((t + TIME_TOL) / net.pattern_step)
    return mults[period % len(mults)]


def next_multiple(t: float, step: float) -> float:
    """The first multiple of step that is later than t."""
    return (math.floor((t + TIME_TOL) / step) + 1) * step


class Simulation:
    def __init__(self, net: Network) -> None:
        self.net = net
        self.solver = Solver(net)
        self.levels = {t.id: t.init_level for t in net.tanks.values()}
        self.cmd = {p.id: p.status for p in net.pipes.values()}
        self.cmd.update({p.id: p.status for p in net.pumps.values()})
        self.speeds = {p.id: p.speed for p in net.pumps.values()}
        self.tank_links = {t: [lk for lk in net.links() if t in (lk.start, lk.end)] for t in net.tanks}

    # ----------------------------------------------------------------- controls

    def apply_controls(self, t: float) -> None:
        for c in self.net.controls:
            if c.at_time is not None:
                fire = abs(t - c.at_time) <= TIME_TOL
            else:
                level = self.levels[c.tank]
                if c.above is not None:
                    fire = level >= c.above - LEVEL_TOL
                else:
                    fire = level <= c.below + LEVEL_TOL
            if not fire:
                continue
            if c.status is not None:
                self.cmd[c.link] = c.status
            if c.speed is not None:
                self.speeds[c.link] = c.speed

    def demands(self, t: float) -> dict[str, float]:
        return {j.id: j.demand * pattern_multiplier(self.net, j.pattern, t)
                for j in self.net.junctions.values()}

    # ----------------------------------------------------------------- tanks

    def tank_inflow(self, tank_id: str, flows: dict[str, float]) -> float:
        q = 0.0
        for lk in self.tank_links[tank_id]:
            if lk.end == tank_id:
                q += flows[lk.id]
            else:
                q -= flows[lk.id]
        return q

    def tank_thresholds(self, tank_id: str) -> list[float]:
        t = self.net.tanks[tank_id]
        levels = [t.min_level, t.max_level]
        for c in self.net.controls:
            if c.tank == tank_id:
                levels.append(c.above if c.above is not None else c.below)
        return levels

    def next_time(self, t: float, flows: dict[str, float]) -> float:
        net = self.net
        candidates = [net.duration, next_multiple(t, net.hydraulic_step),
                      next_multiple(t, net.pattern_step)]
        candidates += [c.at_time for c in net.controls
                       if c.at_time is not None and c.at_time > t + TIME_TOL]
        for tid, tank in net.tanks.items():
            rate = self.tank_inflow(tid, flows) / tank.area  # m/s
            if abs(rate) < 1e-15:
                continue
            level = self.levels[tid]
            for v in self.tank_thresholds(tid):
                if (rate > 0 and v > level + LEVEL_TOL) or (rate < 0 and v < level - LEVEL_TOL):
                    candidates.append(t + (v - level) / rate)
        return min(candidates)

    # ----------------------------------------------------------------- run

    def run(self):
        net = self.net
        t = 0.0
        out = []
        while True:
            self.apply_controls(t)
            demands = self.demands(t)
            snap = self.solver.solve(self.cmd, self.speeds, self.levels, demands)
            out.append((t, dict(self.levels), demands, snap))
            if t >= net.duration - TIME_TOL:
                break
            t_next = min(self.next_time(t, snap.flows), net.duration)
            dt = t_next - t
            for tid, tank in net.tanks.items():
                level = self.levels[tid] + self.tank_inflow(tid, snap.flows) * dt / tank.area
                self.levels[tid] = min(max(level, tank.min_level), tank.max_level)
            t = t_next
        return out
