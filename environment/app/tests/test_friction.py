import math

import pytest

from netsim.hydraulics import colebrook, friction_factor, swamee_jain


def test_laminar():
    assert friction_factor(1000.0, 1e-4) == pytest.approx(0.064)


def test_colebrook_satisfies_equation():
    for re in (5e3, 1e5, 1e7):
        for rel in (0.0, 1e-5, 1e-3, 0.02):
            f = colebrook(re, rel)
            rhs = -2.0 * math.log10(rel / 3.7 + 2.51 / (re * math.sqrt(f)))
            assert 1.0 / math.sqrt(f) == pytest.approx(rhs, rel=1e-12)


def test_swamee_jain_close_to_colebrook():
    assert swamee_jain(1e5, 1e-4) == pytest.approx(colebrook(1e5, 1e-4), rel=0.02)


def test_transition_is_between_the_ends():
    f = friction_factor(3000.0, 1e-4)
    assert 0.032 < f < friction_factor(4000.0, 1e-4) + 1e-3
