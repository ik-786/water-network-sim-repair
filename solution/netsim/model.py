"""Network model: reads the input JSON, validates it and converts it to SI."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

from . import units


class InputError(ValueError):
    """The input file is not a valid network."""


@dataclass
class Junction:
    id: str
    elevation: float  # m
    demand: float  # m^3/s, base demand
    pattern: Optional[str] = None


@dataclass
class Reservoir:
    id: str
    head: float  # m


@dataclass
class Tank:
    id: str
    elevation: float  # m, bottom of the tank
    init_level: float  # m
    min_level: float  # m
    max_level: float  # m
    diameter: float  # m

    @property
    def area(self) -> float:
        return math.pi * self.diameter ** 2 / 4.0


@dataclass
class Pipe:
    id: str
    start: str
    end: str
    length: float  # m
    diameter: float  # m
    roughness: float  # m
    minor_loss: float = 0.0
    check_valve: bool = False
    status: str = "open"

    @property
    def area(self) -> float:
        return math.pi * self.diameter ** 2 / 4.0


@dataclass
class Pump:
    id: str
    start: str
    end: str
    shutoff_head: float  # m at speed 1
    coeff: float  # r in h = h0 - r q^n, h in m, q in m^3/s
    exponent: float
    speed: float = 1.0
    status: str = "open"


@dataclass
class PRV:
    id: str
    start: str
    end: str
    diameter: float  # m
    setting: float  # m of pressure head at the downstream node
    minor_loss: float

    @property
    def area(self) -> float:
        return math.pi * self.diameter ** 2 / 4.0


@dataclass
class Control:
    link: str
    status: Optional[str] = None
    speed: Optional[float] = None
    at_time: Optional[float] = None
    tank: Optional[str] = None
    above: Optional[float] = None  # m of level
    below: Optional[float] = None  # m of level


@dataclass
class Network:
    units: units.UnitSystem
    viscosity: float
    duration: float
    hydraulic_step: float
    pattern_step: float
    patterns: dict[str, list[float]]
    junctions: dict[str, Junction] = field(default_factory=dict)
    reservoirs: dict[str, Reservoir] = field(default_factory=dict)
    tanks: dict[str, Tank] = field(default_factory=dict)
    pipes: dict[str, Pipe] = field(default_factory=dict)
    pumps: dict[str, Pump] = field(default_factory=dict)
    prvs: dict[str, PRV] = field(default_factory=dict)
    controls: list[Control] = field(default_factory=list)

    def links(self):
        yield from self.pipes.values()
        yield from self.pumps.values()
        yield from self.prvs.values()

    def link(self, link_id: str):
        for group in (self.pipes, self.pumps, self.prvs):
            if link_id in group:
                return group[link_id]
        raise KeyError(link_id)

    def node_elevation(self, node_id: str) -> float:
        if node_id in self.junctions:
            return self.junctions[node_id].elevation
        if node_id in self.tanks:
            return self.tanks[node_id].elevation
        return self.reservoirs[node_id].head


def _num(obj: dict, key: str, where: str, default=None, positive=False, nonneg=False) -> float:
    if key not in obj:
        if default is None:
            raise InputError(f"{where}: missing '{key}'")
        return float(default)
    v = obj[key]
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise InputError(f"{where}: '{key}' must be a finite number")
    v = float(v)
    if positive and v <= 0:
        raise InputError(f"{where}: '{key}' must be positive")
    if nonneg and v < 0:
        raise InputError(f"{where}: '{key}' must not be negative")
    return v


def _status(obj: dict, where: str) -> str:
    s = obj.get("status", "open")
    if s not in ("open", "closed"):
        raise InputError(f"{where}: status must be 'open' or 'closed'")
    return s


def load(data: dict) -> Network:
    u = units.get(data.get("units", "SI"))
    if "viscosity" in data:
        nu = _num(data, "viscosity", "network", positive=True) * u.viscosity
    else:
        nu = units.DEFAULT_VISCOSITY
    duration = _num(data, "duration", "network", default=0, nonneg=True)
    hstep = _num(data, "hydraulic_step", "network", default=3600, positive=True)
    pstep = _num(data, "pattern_step", "network", default=3600, positive=True)

    patterns: dict[str, list[float]] = {}
    for pid, mults in data.get("patterns", {}).items():
        if not isinstance(mults, list) or not mults:
            raise InputError(f"pattern {pid}: must be a non-empty list")
        patterns[pid] = [float(m) for m in mults]

    net = Network(units=u, viscosity=nu, duration=duration, hydraulic_step=hstep,
                  pattern_step=pstep, patterns=patterns)

    ids: set[str] = set()

    def new_id(i, kind):
        if not isinstance(i, str) or not i:
            raise InputError(f"{kind}: ids must be non-empty strings")
        if i in ids:
            raise InputError(f"duplicate id {i!r}")
        ids.add(i)
        return i

    for j in data.get("junctions", []):
        jid = new_id(j.get("id"), "junction")
        w = f"junction {jid}"
        pat = j.get("pattern")
        if pat is not None and pat not in patterns:
            raise InputError(f"{w}: unknown pattern {pat!r}")
        net.junctions[jid] = Junction(jid, _num(j, "elevation", w) * u.head,
                                      _num(j, "demand", w, default=0) * u.flow, pat)
    for r in data.get("reservoirs", []):
        rid = new_id(r.get("id"), "reservoir")
        net.reservoirs[rid] = Reservoir(rid, _num(r, "head", f"reservoir {rid}") * u.head)
    for t in data.get("tanks", []):
        tid = new_id(t.get("id"), "tank")
        w = f"tank {tid}"
        tank = Tank(tid, _num(t, "elevation", w) * u.head,
                    _num(t, "init_level", w, nonneg=True) * u.head,
                    _num(t, "min_level", w, nonneg=True) * u.head,
                    _num(t, "max_level", w, positive=True) * u.head,
                    _num(t, "diameter", w, positive=True) * u.tank_diameter)
        if not tank.min_level <= tank.init_level <= tank.max_level or tank.min_level >= tank.max_level:
            raise InputError(f"{w}: need min_level <= init_level <= max_level and min_level < max_level")
        net.tanks[tid] = tank

    nodes = set(net.junctions) | set(net.reservoirs) | set(net.tanks)
    if not net.reservoirs and not net.tanks:
        raise InputError("the network needs at least one reservoir or tank")

    def ends(obj, w):
        s, e = obj.get("start"), obj.get("end")
        if s not in nodes or e not in nodes:
            raise InputError(f"{w}: start and end must be existing nodes")
        if s == e:
            raise InputError(f"{w}: start and end must differ")
        return s, e

    for p in data.get("pipes", []):
        pid = new_id(p.get("id"), "pipe")
        w = f"pipe {pid}"
        s, e = ends(p, w)
        net.pipes[pid] = Pipe(pid, s, e,
                              _num(p, "length", w, positive=True) * u.length,
                              _num(p, "diameter", w, positive=True) * u.diameter,
                              _num(p, "roughness", w, nonneg=True) * u.roughness,
                              _num(p, "minor_loss", w, default=0, nonneg=True),
                              bool(p.get("check_valve", False)), _status(p, w))
    for p in data.get("pumps", []):
        pid = new_id(p.get("id"), "pump")
        w = f"pump {pid}"
        s, e = ends(p, w)
        n = _num(p, "exponent", w, positive=True)
        if not 1.0 <= n <= 3.0:
            raise InputError(f"{w}: exponent must be between 1 and 3")
        net.pumps[pid] = Pump(pid, s, e,
                              _num(p, "shutoff_head", w, positive=True) * u.head,
                              u.pump_coefficient(_num(p, "coeff", w, positive=True), n), n,
                              _num(p, "speed", w, default=1, nonneg=True), _status(p, w))
    for v in data.get("prvs", []):
        vid = new_id(v.get("id"), "prv")
        w = f"prv {vid}"
        s, e = ends(v, w)
        if s not in net.junctions or e not in net.junctions:
            raise InputError(f"{w}: a PRV must connect two junctions")
        net.prvs[vid] = PRV(vid, s, e, _num(v, "diameter", w, positive=True) * u.diameter,
                            _num(v, "setting", w) * u.pressure,
                            _num(v, "minor_loss", w, positive=True))

    for i, c in enumerate(data.get("controls", [])):
        w = f"control {i}"
        lk = c.get("link")
        if lk not in net.pipes and lk not in net.pumps:
            raise InputError(f"{w}: controls act on pipes and pumps only")
        status = c.get("status")
        if status is not None and status not in ("open", "closed"):
            raise InputError(f"{w}: status must be 'open' or 'closed'")
        speed = None
        if "speed" in c:
            if lk not in net.pumps:
                raise InputError(f"{w}: only pumps have a speed")
            speed = _num(c, "speed", w, nonneg=True)
        if status is None and speed is None:
            raise InputError(f"{w}: give a status, a speed or both")
        ctl = Control(lk, status, speed)
        if "at_time" in c:
            ctl.at_time = _num(c, "at_time", w, nonneg=True)
        elif "tank" in c:
            if c["tank"] not in net.tanks:
                raise InputError(f"{w}: unknown tank {c['tank']!r}")
            ctl.tank = c["tank"]
            if ("above" in c) == ("below" in c):
                raise InputError(f"{w}: give exactly one of 'above' and 'below'")
            if "above" in c:
                ctl.above = _num(c, "above", w) * u.head
            else:
                ctl.below = _num(c, "below", w) * u.head
        else:
            raise InputError(f"{w}: give 'at_time' or 'tank'")
        net.controls.append(ctl)
    return net
