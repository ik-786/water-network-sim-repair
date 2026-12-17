"""The defects planted in the simulator the agent receives.

Each entry is an exact edit of the reference solution (solution/netsim). The
environment's copy (environment/app/netsim) is the reference with every edit
applied; dev/build_env.py writes it. scripts/run_local.py also builds one
variant per entry, with only that edit applied, and requires each variant to
score 0, which shows that no single defect can be left in place.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Bug:
    name: str
    file: str  # relative to the netsim package
    fixed: str
    broken: str
    what: str
    shows_when: str


BUGS = [
    Bug("viscosity_ignored", "hydraulics.py",
        "self.nu = net.viscosity",
        "self.nu = 1.0e-6  # kinematic viscosity of water, m^2/s",
        "the viscosity given in the input is read but never used",
        "any network whose fluid is not water at 20 C"),
    Bug("transition_endpoint", "hydraulics.py",
        "f_hi = colebrook(RE_TURBULENT, rel_rough)",
        "f_hi = swamee_jain(RE_TURBULENT, rel_rough)",
        "the transition zone interpolates towards the Swamee-Jain approximation instead of Colebrook-White",
        "pipes with 2000 < Re < 4000"),
    Bug("minor_loss_direction", "hydraulics.py",
        "hm = pipe.minor_loss * vh",
        "hm = pipe.minor_loss * v * v / (2.0 * G)",
        "the minor loss always opposes flow from start to end, even when the flow is reversed",
        "pipes with a minor-loss coefficient that carry flow from end to start"),
    Bug("affinity_head", "hydraulics.py",
        "h0 = speed * speed * pump.shutoff_head",
        "h0 = speed * pump.shutoff_head",
        "the shutoff head scales with speed instead of speed squared",
        "pumps not at speed 1"),
    Bug("shutoff_check_full_speed", "hydraulics.py",
        "lift < shutoff_head(pump, speeds[pid]) - TOL_H",
        "lift < pump.shutoff_head - TOL_H",
        "a shut pump is reopened by comparing the lift with its full-speed shutoff head",
        "a slowed pump that cannot reach the downstream head"),
    Bug("prv_setting_as_head", "hydraulics.py",
        "return self.net.junctions[prv.end].elevation + prv.setting",
        "return prv.setting",
        "the PRV setting (a pressure) is used as a head",
        "PRVs whose downstream node is not at elevation 0"),
    Bug("tank_outlets_ignored", "simulation.py",
        "self.tank_links = {t: [lk for lk in net.links() if t in (lk.start, lk.end)] for t in net.tanks}",
        "self.tank_links = {t: [lk for lk in net.links() if lk.end == t] for t in net.tanks}",
        "only links drawn into a tank count towards its level",
        "links whose start node is a tank"),
    Bug("no_level_events", "simulation.py",
        """        for tid, tank in net.tanks.items():
            rate = self.tank_inflow(tid, flows) / tank.area  # m/s
            if abs(rate) < 1e-15:
                continue
            level = self.levels[tid]
            for v in self.tank_thresholds(tid):
                if (rate > 0 and v > level + LEVEL_TOL) or (rate < 0 and v < level - LEVEL_TOL):
                    candidates.append(t + (v - level) / rate)
""",
        "",
        "the step is not cut short when a tank reaches a control level or a limit",
        "tanks with level controls, or that fill or empty"),
    Bug("steps_not_on_clock", "simulation.py",
        "next_multiple(t, net.hydraulic_step)",
        "t + net.hydraulic_step",
        "after an off-grid snapshot the next regular one is a full step later instead of on the clock",
        "any event between hydraulic steps"),
    Bug("pattern_period_rounded", "simulation.py",
        "period = math.floor((t + TIME_TOL) / net.pattern_step)",
        "period = round(t / net.pattern_step)",
        "the pattern period is rounded instead of truncated",
        "snapshots in the second half of a pattern period"),
    Bug("us_roughness_in_mm", "units.py",
        "roughness=1.0e-3 * FOOT, head=FOOT",
        "roughness=1.0e-3, head=FOOT",
        "US roughness (millifeet) is converted as if it were millimetres",
        "US-unit networks"),
]


def apply(sources: dict[str, str], bugs) -> dict[str, str]:
    """Return a copy of {file: text} with the given bugs applied."""
    out = dict(sources)
    for b in bugs:
        text = out[b.file]
        count = text.count(b.fixed)
        if count != 1:
            raise ValueError(f"bug {b.name}: expected exactly one match in {b.file}, found {count}")
        out[b.file] = text.replace(b.fixed, b.broken)
    return out
