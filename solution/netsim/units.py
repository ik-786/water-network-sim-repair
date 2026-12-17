"""Unit systems.

Everything inside the simulator is SI: m, s, m^3/s, m of water head. Input is
converted once when the network is read and results are converted back when
they are written. See docs/SPEC.md, section "Units".
"""

from __future__ import annotations

G = 9.80665  # m/s^2

FOOT = 0.3048  # m
INCH = 0.0254  # m
US_GALLON = 3.785411784e-3  # m^3
PSI = 0.70307  # m of water head per psi

DEFAULT_VISCOSITY = 1.0e-6  # m^2/s, water at about 20 C


class UnitSystem:
    """Factors that turn a value in the input's units into SI."""

    def __init__(self, name: str, flow: float, length: float, diameter: float,
                 roughness: float, head: float, pressure: float, tank_diameter: float,
                 viscosity: float) -> None:
        self.name = name
        self.flow = flow
        self.length = length
        self.diameter = diameter
        self.roughness = roughness
        self.head = head
        self.pressure = pressure
        self.tank_diameter = tank_diameter
        self.viscosity = viscosity

    def pump_coefficient(self, r: float, n: float) -> float:
        """Convert the r of h = h0 - r q^n so that h is in m when q is in m^3/s."""
        return r * self.head / self.flow ** n


SI = UnitSystem("SI", flow=1.0e-3, length=1.0, diameter=1.0e-3, roughness=1.0e-3,
                head=1.0, pressure=1.0, tank_diameter=1.0, viscosity=1.0)

US = UnitSystem("US", flow=US_GALLON / 60.0, length=FOOT, diameter=INCH,
                roughness=1.0e-3 * FOOT, head=FOOT, pressure=PSI, tank_diameter=FOOT,
                viscosity=FOOT * FOOT)

SYSTEMS = {"SI": SI, "US": US}


def get(name: str) -> UnitSystem:
    try:
        return SYSTEMS[name]
    except KeyError:
        raise ValueError(f"unknown unit system {name!r}, expected one of {sorted(SYSTEMS)}") from None
