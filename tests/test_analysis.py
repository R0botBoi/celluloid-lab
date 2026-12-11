"""Offline checks of the shot analysis (no cloud)."""

import math

import numpy as np
import pytest

from celluloid_lab import network, storage
from celluloid_lab.cloud import CloudError
from celluloid_lab.runs import Worker, counts_to_bits


def counts_from(bits: np.ndarray) -> dict:
    out = {}
    for row in bits:
        k = "".join(map(str, row))
        out[k] = out.get(k, 0) + 1
    return out


def test_mutual_information_limits():
    rng = np.random.default_rng(1)
    S = 2000
    a = rng.integers(0, 2, S)
    b = rng.integers(0, 2, S)
    bits = np.c_[a, a, 1 - a, b].astype(np.uint8)
    mi = network.mutual_information(bits)
    assert abs(mi[0, 1] - 1) < 0.01 and abs(mi[0, 2] - 1) < 0.01  # copies and anti-copies carry 1 bit
    assert mi[0, 3] < 0.003  # independent: ~0 after the Miller-Madow correction


def test_null_threshold_separates_real_links():
    rng = np.random.default_rng(2)
    S = 1000
    a = rng.integers(0, 2, S)
    noisy = np.where(rng.random(S) < 0.2, 1 - a, a)  # 20 % flips: MI ~ 0.28 bit
    indep = rng.integers(0, 2, (S, 4))
    bits = np.c_[a, noisy, indep].astype(np.uint8)
    net = network.shot_network(counts_from(bits), "chain")
    pairs = {(e["i"], e["j"]) for e in net["edges"]}
    assert (0, 1) in pairs
    assert len(pairs) <= 2  # at most one false positive among 14 null pairs at the 99th percentile
    assert net["measures"]["links"] == len(pairs)


def test_exact_network_product_and_bell():
    prod = np.zeros(8, complex)
    prod[0b101] = 1
    ex = network.exact_network(prod, "chain")
    assert np.allclose(ex["quantum_mi"], 0) and ex["activation"] == [1.0, 0.0, 1.0]
    bell = np.zeros(8, complex)
    bell[0b000] = bell[0b110] = 1 / math.sqrt(2)  # atoms 0, 1 in a Bell pair, atom 2 alone
    ex = network.exact_network(bell, "chain")
    assert abs(ex["quantum_mi"][0][1] - 1.0) < 1e-9  # Renyi-2 MI 2 bits, halved (Hillberry Eq. 14)
    assert abs(ex["classical_mi"][0][1] - 1.0) < 1e-9


def test_tokens_and_seeds():
    toks = network.tokenize("The cat sat on the warm mat.")
    assert toks == ["The", "cat", "sat", "on", "the", "warm", "mat"]
    assert network.default_seeds(toks) == [0, 1, 1, 0, 0, 1, 1]
    assert network.default_seeds(["a", "of"]) == [1, 0]


def test_validate_network_and_store():
    p = network.validate_network(dict(text="one two three four", rule="goldilocks", steps=3))
    assert p["register"] == "chain:4" and p["exact"]
    with pytest.raises(ValueError):
        network.validate_network(dict(text="too short"))
    s = storage.validate_store(dict(data="Hi", register="ring:8", rule="edge", steps=2))
    assert s["bits"] == "0100100001101001"
    with pytest.raises(ValueError):
        storage.validate_store(dict(data="x" * 40, register="ring:8"))


def test_shot_stats_against_exact_distribution():
    x = "0110"
    probs = np.zeros(16)
    probs[int(x, 2)] = 1.0
    st = storage.shot_stats({x: 500}, x, probs)
    assert st["p_input"] == 1.0 and st["hamming"] == 0
    assert abs(st["xeb"] - st["xeb_ideal"]) < 1e-9
    flat = np.full(16, 1 / 16)
    st = storage.shot_stats({"0000": 250, "1111": 250}, x, flat)
    assert abs(st["xeb"]) < 1e-9 and st["hamming"] == 2


def test_configuration_check_catches_cloud_defaults():
    job = dict(n=0, spec=dict(shots=500, fracs=[0.5, 1.0]))
    Worker.check_honoured(job, {0.5: {"00": 500}, 1.0: {"01": 500}})
    with pytest.raises(CloudError):
        Worker.check_honoured(job, {1.0: {"00": 1000}})  # what the cloud does when it drops a configuration


def test_counts_to_bits():
    b = counts_to_bits({"01": 2, "10": 1})
    assert b.shape == (3, 2) and b.sum() == 3
