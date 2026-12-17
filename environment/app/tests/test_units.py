import pytest

from netsim import units


def test_si_factors():
    assert units.SI.flow == pytest.approx(1e-3)
    assert units.SI.diameter == pytest.approx(1e-3)
    assert units.SI.roughness == pytest.approx(1e-3)


def test_us_flow_is_gpm():
    # 1000 gpm is about 63.09 L/s
    assert 1000 * units.US.flow * 1000 == pytest.approx(63.0902, rel=1e-5)


def test_us_lengths():
    assert units.US.length == pytest.approx(0.3048)
    assert units.US.diameter == pytest.approx(0.0254)


def test_us_roughness():
    # roughness is given in thousandths of a length unit
    assert units.US.roughness == pytest.approx(1e-3)


def test_pump_coefficient_si():
    # h = h0 - r q^n with q in L/s: r = 0.05 -> 0.05 * 1000^2 with q in m^3/s
    assert units.SI.pump_coefficient(0.05, 2.0) == pytest.approx(5e4)
