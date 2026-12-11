"""Offline checks of the physics layer (local emu-sv, no cloud)."""

import math

import numpy as np
import pytest

from celluloid_lab import physics


def test_registers_have_unit_nearest_neighbour_spacing():
    for spec in ["ring:10", "chain:7", "zigzag:9", "grid:10", "square:4x3"]:
        reg = physics.make_register(spec)
        d = reg.dist[np.triu_indices(reg.N, 1)]
        assert abs(d.min() - 1.0) < 1e-9, spec
        assert reg.neighbours(), spec
    assert physics.make_register("grid:10").N == 10
    assert physics.make_register("square:4x3").N == 12


@pytest.mark.parametrize("bad", ["ring:2", "triangle:5", "ring:x", "ring:30", "square:1x5"])
def test_bad_register_specs(bad):
    with pytest.raises(ValueError):
        physics.make_register(bad)


def test_rules_and_custom_validation():
    assert physics.resolve_rule("edge").omega == 1.0
    r = physics.resolve_rule("custom", 0.5, 1.9)
    assert r.res == 2.0 and r.c_over_v2 == 0
    with pytest.raises(ValueError):
        physics.resolve_rule("custom", 5.0, 1.0)
    with pytest.raises(ValueError):
        physics.resolve_rule("nope")


def test_text_bits_roundtrip_and_blocks():
    for text in ["Hi!", "QCA ok", "한글"]:
        assert physics.bits_to_text(physics.text_to_bits(text)) == text
    blocks = physics.split_blocks("1" * 23, 10)
    assert [len(b) for b in blocks] == [10, 10, 10] and blocks[-1] == "111" + "0" * 7


def test_flip_is_x_on_the_named_atoms():
    v = np.zeros(2**4, complex)
    v[int("0110", 2)] = 1
    w = physics.flip(v, [0, 2])
    assert w[int("1100", 2)] == 1


def _p_input(reg, rule, steps, x, key_rule=None, key_steps=None, damage=(), digits=physics.AMPLITUDE_DIGITS):
    comp = physics.build_sequence(reg.coords, rule.omega, rule.delta, steps)
    stored = physics.local_states(comp, physics.product_state(x), [1.0])[0]
    if damage:
        stored = physics.flip(stored, damage)
    init = np.conj(physics.round_sig(stored, digits) if digits else stored)
    kr, ks = key_rule or rule, key_steps or steps
    comp2 = physics.build_sequence(reg.coords, kr.omega, kr.delta, ks)
    out = physics.local_states(comp2, physics.dense_state(init, None), [1.0])[0]
    return float(abs(out[int(x, 2)]) ** 2), stored


def test_exact_reversal_by_conjugation_returns_the_input():
    reg = physics.make_register("ring:8")
    p, stored = _p_input(reg, physics.RULES["edge"], 4, "10110010")
    assert abs(stored[int("10110010", 2)]) ** 2 < 0.05  # the data really was scrambled
    assert p > 1 - 1e-9  # and comes back exactly, after rounding to 7 significant digits


def test_wrong_key_and_damage_break_retrieval():
    reg = physics.make_register("ring:8")
    x = "10110010"
    p_wrong, _ = _p_input(reg, physics.RULES["edge"], 4, x, key_rule=physics.RULES["scrambler"])
    p_steps, _ = _p_input(reg, physics.RULES["edge"], 4, x, key_steps=3)
    p_damage, _ = _p_input(reg, physics.RULES["edge"], 4, x, damage=[3])
    assert p_wrong < 0.2 and p_steps < 0.2 and p_damage < 0.2


def test_local_emu_sv_matches_closed_form_two_atoms():
    """Two isolated atoms (far apart): each Rabi-oscillates, P(r) = sin^2(Omega t / 2) at delta = 0."""
    import emu_sv  # noqa: F401

    from celluloid_lab.physics import Register

    reg = Register("pair", "pair", np.array([[0.0, 0.0], [40.0, 0.0]]))
    comp = physics.build_sequence(reg.coords, 0.5, 0.0, 0.5)  # half a step: Omega t = pi / 2
    psi = physics.local_states(comp, physics.product_state("00"), [1.0])[0]
    p_r = np.abs(psi.reshape(2, 2)) ** 2
    expect = math.sin(0.5 * comp.t_fwd / 2) ** 2
    assert abs(p_r[1].sum() - expect) < 1e-3


def test_echo_sequence_has_two_legs():
    reg = physics.make_register("ring:8")
    r = physics.RULES["reversible"]
    comp = physics.build_sequence(reg.coords, r.omega, r.delta, 2, delta_rev=r.delta_rev(reg.v2))
    assert comp.t_rev > 0 and abs(comp.t_rev - comp.t_fwd) < 0.05
    assert comp.duration_ns > 2 * 2 * math.pi / r.omega / physics.ANALOG_ENERGY_UNIT * 1e3 * 0.95


def test_hardware_note_edge_rule():
    h = physics.hardware_note(1.0, 1.75, 4, physics.make_register("ring:10"))
    assert h["limited_by"] == "amplitude"
    assert abs(h["energy_unit"] - 12.566) < 1e-2  # Omega_max / Omega
    assert 6.0 < h["spacing_um"] < 7.0 and h["fits"]
