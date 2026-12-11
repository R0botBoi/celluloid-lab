"""Storing data in a Rydberg register: the storage direction of Project Ce[]uloid, run on Pasqal Cloud.

Store (run kind "store")
    The data (UTF-8 text or raw bits) is cut into N-bit blocks, one per register load. Each block is written
    into the atoms as a product state |x> (1 = Rydberg) and evolved under the key rule (omega, delta) for s QCA
    steps. Pasqal Cloud's emu-sv measures the register after every step: this is what anyone reading the register
    without the key gets. The stored quantum state itself cannot be returned by the cloud (it returns
    measurements only), so the same evolution is also run on local emu-sv to hold the state between store and
    retrieve. The cloud shots are checked against that local state (linear cross-entropy).

Retrieve (run kind "retrieve"), two methods
    exact   The key holder applies U(-t) for their key. The Rydberg array cannot run time backwards; on the
            emulator the reversal is exact because H is real: running the key rule forward on conj(stored state)
            gives conj(U(-t) stored state). The conjugated stored state is sent to Pasqal Cloud as the job's
            initial state and the cloud evolves it under the key. Right key -> the data returns; wrong key,
            damaged atoms or drifted atoms -> errors. Limited to 11 atoms by the cloud's configuration size.
    native  The hardware-native alternative: one cloud job loads |x>, runs the store rule forward, then the
            key's pi-phase reverse leg (phase pi, detuning 2 Delta_res - Delta + c V2). Works at any size the
            cloud runs, but only rules near a resonance reverse well (P1: the reversible rule, about 0.5-0.75).

Decoding uses only the measured shots: the most frequent bitstring of each block (and, as a second estimate,
the per-atom majority). The original data is used only to score the result.
"""

from __future__ import annotations

import math
import re

import numpy as np

from . import physics
from .runs import RunStore, counts_to_bits, job_spec

MAX_BLOCKS = 8
SHOTS_RANGE = (100, 2000)


# -------------------------------------------------------------------------------------------------------
# validation
# -------------------------------------------------------------------------------------------------------


def _key(body: dict, prefix: str = "") -> dict:
    rule = physics.resolve_rule(body.get(prefix + "rule"), body.get(prefix + "omega"), body.get(prefix + "delta"))
    steps = int(body.get(prefix + "steps", 4))
    if not 1 <= steps <= physics.MAX_STEPS:
        raise ValueError(f"steps must be between 1 and {physics.MAX_STEPS}")
    return dict(rule=rule.as_dict(), steps=steps)


def _shots(body: dict, default: int = 500) -> int:
    shots = int(body.get("shots", default))
    if not SHOTS_RANGE[0] <= shots <= SHOTS_RANGE[1]:
        raise ValueError(f"shots must be between {SHOTS_RANGE[0]} and {SHOTS_RANGE[1]}")
    return shots


def validate_store(body: dict) -> dict:
    kind = body.get("data_kind", "text")
    data = str(body.get("data", ""))
    if kind == "text":
        if not data:
            raise ValueError("type something to store")
        bits = physics.text_to_bits(data)
    elif kind == "bits":
        bits = re.sub(r"\s+", "", data)
        if not bits or set(bits) - {"0", "1"}:
            raise ValueError("bits must be a string of 0 and 1")
    else:
        raise ValueError("data_kind must be 'text' or 'bits'")
    reg = physics.make_register(str(body.get("register", "ring:10")))
    if reg.N > physics.LOCAL_EXACT_MAX_ATOMS:
        raise ValueError(f"storage registers are limited to {physics.LOCAL_EXACT_MAX_ATOMS} atoms (the stored "
                         "state is held by local emu-sv between store and retrieve)")
    n_blocks = math.ceil(len(bits) / reg.N)
    if n_blocks > MAX_BLOCKS:
        raise ValueError(f"{len(bits)} bits need {n_blocks} blocks of {reg.N}; the limit is {MAX_BLOCKS} blocks "
                         f"({MAX_BLOCKS * reg.N} bits)")
    return dict(data_kind=kind, data=data, bits=bits, register=reg.spec, key=_key(body), shots=_shots(body))


def validate_retrieve(body: dict, store_run: dict) -> dict:
    if store_run["kind"] != "store":
        raise ValueError("retrieval needs a store run")
    if store_run["stage"] == "prepare":
        raise ValueError("that store run has not prepared its register yet")
    method = body.get("method", "exact")
    reg = physics.make_register(store_run["params"]["register"])
    if method not in ("exact", "native"):
        raise ValueError("method must be 'exact' or 'native'")
    if method == "exact" and reg.N > physics.CLOUD_STATE_MAX_ATOMS:
        raise ValueError(f"exact retrieval sends the stored state to Pasqal Cloud, which accepts at most "
                         f"{physics.CLOUD_STATE_MAX_ATOMS} atoms; use the native echo for {reg.N} atoms")
    damage = sorted({int(a) for a in body.get("damage", [])})
    if any(not 0 <= a < reg.N for a in damage):
        raise ValueError(f"damaged atoms must be between 0 and {reg.N - 1}")
    if method == "native" and damage:
        raise ValueError("damage can only be applied to a stored state (exact method)")
    drift = float(body.get("drift", 0.0))
    if not 0 <= drift <= 0.1:
        raise ValueError("drift must be between 0 and 0.1 lattice spacings")
    return dict(store_id=store_run["id"], method=method, key=_key(body), damage=damage, drift=drift,
                drift_seed=int(body.get("drift_seed", 7)), shots=_shots(body))


# -------------------------------------------------------------------------------------------------------
# store
# -------------------------------------------------------------------------------------------------------


def _rule(d: dict) -> physics.Rule:
    return physics.Rule(d["name"], d["omega"], d["delta"], d["res"], d["c_over_v2"], d.get("summary", ""))


def sequence_info(compiled: physics.Compiled) -> dict:
    return dict(duration_ns=compiled.duration_ns, omega_rad_us=compiled.omega_rad_us,
                delta_rad_us=compiled.delta_rad_us, delta_rev_rad_us=compiled.delta_rev_rad_us,
                energy_unit_rad_us=compiled.energy_unit, spacing_um=_spacing_um(compiled))


def _spacing_um(compiled) -> float | None:
    try:
        reg = compiled.compiled_sequence.register
        pos = np.array([reg.qubits[q].as_array() for q in reg.qubit_ids], dtype=float)
        d = np.linalg.norm(pos[:, None] - pos[None], axis=-1)
        return float(np.min(d[d > 0]))
    except Exception:
        return None


class Store:
    @staticmethod
    def prepare(store: RunStore, run: dict):
        p = run["params"]
        reg = physics.make_register(p["register"])
        rule, steps = _rule(p["key"]["rule"]), p["key"]["steps"]
        blocks = physics.split_blocks(p["bits"], reg.N)
        compiled = physics.build_sequence(reg.coords, rule.omega, rule.delta, steps)
        fracs = physics.step_fracs(steps)
        specs = []
        for b, x in enumerate(blocks):
            states = physics.local_states(compiled, physics.product_state(x), fracs)
            store.save_array(run, f"block{b}_stored", states[-1])
            store.save_array(run, f"block{b}_probs", np.array([np.abs(s) ** 2 for s in states], dtype=np.float64))
            specs.append(job_spec("store", f"store block {b}", reg.coords, rule.omega, rule.delta, steps, fracs,
                                  p["shots"], init_bits=x, block=b))
            store.log(run, f"block {b}: |{x}> evolved on local emu-sv ({steps} steps); stored state saved")
        summary = dict(register=reg.as_dict(), blocks=blocks, n_bits=len(p["bits"]), key=p["key"],
                       sequence=sequence_info(compiled),
                       hardware=physics.hardware_note(rule.omega, rule.delta, steps, reg),
                       exact_retrieval=reg.N <= physics.CLOUD_STATE_MAX_ATOMS)
        return specs, summary

    @staticmethod
    def analyze(store: RunStore, run: dict) -> dict:
        p, s = run["params"], run["summary"]
        N = s["register"]["N"]
        steps = p["key"]["steps"]
        out_blocks = []
        modes = []
        for job in run["jobs"]:
            b = job["spec"]["block"]
            x = s["blocks"][b]
            counts = store.load_counts(run["id"], job["counts"])
            probs = store.load_array(run["id"], f"block{b}_probs.npy")
            per_step = []
            for k, t in enumerate(sorted(counts)):
                c = counts[t]
                per_step.append(shot_stats(c, x, probs[k] if k < len(probs) else None) | dict(step=k + 1))
            final = counts[max(counts)]
            mode = max(final, key=final.get)
            modes.append(mode)
            out_blocks.append(dict(block=b, input=x, steps=per_step, top=top_outcomes(final, x),
                                   occupation=[occupation(counts[t]).round(4).tolist() for t in sorted(counts)],
                                   eavesdrop_mode=mode, eavesdrop_errors=physics.hamming(mode, x)))
        bits_read = "".join(modes)[: s["n_bits"]]
        res = dict(blocks=out_blocks, steps=steps, N=N, eavesdrop_bits=bits_read,
                   eavesdrop_bit_errors=physics.hamming(bits_read, p["bits"]))
        if p["data_kind"] == "text":
            res["eavesdrop_text"] = physics.bits_to_text(bits_read)
        return res


# -------------------------------------------------------------------------------------------------------
# retrieve
# -------------------------------------------------------------------------------------------------------


class Retrieve:
    @staticmethod
    def prepare(store: RunStore, run: dict):
        p = run["params"]
        parent = store.load(p["store_id"])
        sp, ss = parent["params"], parent["summary"]
        reg = physics.make_register(sp["register"])
        phys_reg = reg.jittered(p["drift"], p["drift_seed"]) if p["drift"] > 0 else reg
        store_rule, store_steps = _rule(sp["key"]["rule"]), sp["key"]["steps"]
        key_rule, key_steps = _rule(p["key"]["rule"]), p["key"]["steps"]
        specs = []
        summary = dict(register=reg.as_dict(), method=p["method"], key=p["key"], store_key=sp["key"],
                       blocks=ss["blocks"], n_bits=ss["n_bits"], damage=p["damage"], drift=p["drift"],
                       key_matches=(p["key"] == sp["key"]))
        if p["drift"] > 0:
            summary["drifted_coords"] = phys_reg.as_dict()["coords"]
        if p["method"] == "exact":
            compiled = physics.build_sequence(phys_reg.coords, key_rule.omega, key_rule.delta, key_steps)
            fracs = physics.step_fracs(key_steps)
            for b, x in enumerate(ss["blocks"]):
                vec = store.load_array(parent["id"], f"block{b}_stored.npy")
                if p["damage"]:
                    vec = physics.flip(vec, p["damage"])
                init = np.conj(physics.round_sig(vec, physics.AMPLITUDE_DIGITS))
                name = store.save_array(run, f"block{b}_init", init)
                states = physics.local_states(compiled, physics.dense_state(init, None), fracs)
                store.save_array(run, f"block{b}_probs", np.array([np.abs(v) ** 2 for v in states]))
                specs.append(job_spec("retrieve", f"retrieve block {b}", phys_reg.coords, key_rule.omega,
                                      key_rule.delta, key_steps, fracs, p["shots"], init_state=name, block=b))
                store.log(run, f"block {b}: conjugated stored state prepared"
                               + (f" with atoms {p['damage']} flipped" if p["damage"] else ""))
            summary["sequence"] = sequence_info(compiled)
            summary["times"] = [dict(leg="reverse", step=k + 1) for k in range(key_steps)]
        else:
            delta_rev = key_rule.delta_rev(reg.v2)
            compiled = physics.build_sequence(phys_reg.coords, store_rule.omega, store_rule.delta, store_steps,
                                              delta_rev=delta_rev, omega_rev=key_rule.omega, steps_rev=key_steps)
            t_step_f = compiled.t_fwd / store_steps
            t_step_r = compiled.t_rev / key_steps
            total = compiled.t_fwd + compiled.t_rev
            fracs = [k * t_step_f / total for k in range(1, store_steps + 1)] + \
                    [(compiled.t_fwd + k * t_step_r) / total for k in range(1, key_steps + 1)]
            fracs[-1] = 1.0
            summary["times"] = [dict(leg="forward", step=k) for k in range(1, store_steps + 1)] + \
                               [dict(leg="reverse", step=k) for k in range(1, key_steps + 1)]
            summary["delta_rev"] = delta_rev
            for b, x in enumerate(ss["blocks"]):
                if reg.N <= 16:
                    states = physics.local_states(compiled, physics.product_state(x), fracs)
                    store.save_array(run, f"block{b}_probs", np.array([np.abs(v) ** 2 for v in states]))
                specs.append(job_spec("retrieve", f"native echo block {b}", phys_reg.coords, store_rule.omega,
                                      store_rule.delta, store_steps, fracs, p["shots"], init_bits=x, block=b,
                                      delta_rev=delta_rev, omega_rev=key_rule.omega, steps_rev=key_steps))
            summary["sequence"] = sequence_info(compiled)
            store.log(run, f"native echo: forward {store_rule.name} x{store_steps}, then pi-phase leg "
                           f"(Omega {key_rule.omega:g}, Delta_rev {delta_rev:.4f}) x{key_steps}")
        summary["hardware"] = physics.hardware_note(key_rule.omega, key_rule.delta, key_steps, reg)
        return specs, summary

    @staticmethod
    def analyze(store: RunStore, run: dict) -> dict:
        p, s = run["params"], run["summary"]
        out_blocks, modes, majs = [], [], []
        for job in run["jobs"]:
            b = job["spec"]["block"]
            x = s["blocks"][b]
            counts = store.load_counts(run["id"], job["counts"])
            try:
                probs = store.load_array(run["id"], f"block{b}_probs.npy")
            except (KeyError, FileNotFoundError, OSError):
                probs = None
            per_t = []
            for k, t in enumerate(sorted(counts)):
                pk = probs[k] if probs is not None and k < len(probs) else None
                per_t.append(shot_stats(counts[t], x, pk) | s["times"][k])
            final = counts[max(counts)]
            mode = max(final, key=final.get)
            maj = "".join("1" if v > 0.5 else "0" for v in occupation(final))
            modes.append(mode)
            majs.append(maj)
            out_blocks.append(dict(block=b, input=x, times=per_t, top=top_outcomes(final, x), decoded=mode,
                                   decoded_errors=physics.hamming(mode, x), majority=maj,
                                   majority_errors=physics.hamming(maj, x),
                                   occupation=[occupation(counts[t]).round(4).tolist() for t in sorted(counts)]))
        sp = store.load(p["store_id"])["params"]
        bits = "".join(modes)[: s["n_bits"]]
        bits_maj = "".join(majs)[: s["n_bits"]]
        res = dict(blocks=out_blocks, bits=bits, bit_errors=physics.hamming(bits, sp["bits"]),
                   bits_majority=bits_maj, bit_errors_majority=physics.hamming(bits_maj, sp["bits"]),
                   n_bits=s["n_bits"], exact_match=(bits == sp["bits"]))
        if sp["data_kind"] == "text":
            res["text"] = physics.bits_to_text(bits)
            res["text_majority"] = physics.bits_to_text(bits_maj)
            res["original_text"] = sp["data"]
        return res


# -------------------------------------------------------------------------------------------------------
# shot statistics
# -------------------------------------------------------------------------------------------------------


def occupation(counts: dict[str, int]) -> np.ndarray:
    bits = counts_to_bits(counts)
    return bits.mean(axis=0)


def top_outcomes(counts: dict[str, int], x: str, k: int = 6) -> list[dict]:
    tot = sum(counts.values())
    items = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:k]
    return [dict(bits=b, count=c, frac=c / tot, errors=physics.hamming(b, x)) for b, c in items]


def shot_stats(counts: dict[str, int], x: str, probs: np.ndarray | None) -> dict:
    """P(input), mean Hamming distance and distinct outcomes from the shots; with the local exact distribution,
    the same quantities exactly and the linear cross-entropy check of the shots against it."""
    tot = sum(counts.values())
    keys = list(counts)
    c = np.array([counts[k] for k in keys], dtype=float)
    ham = np.array([physics.hamming(k, x) for k in keys], dtype=float)
    out = dict(shots=tot, p_input=counts.get(x, 0) / tot, p_input_err=math.sqrt(max(counts.get(x, 0), 1)) / tot,
               hamming=float((c * ham).sum() / tot), distinct=len(keys))
    if probs is not None:
        N = len(x)
        idx = np.array([int(k, 2) for k in keys])
        p_shot = probs[idx]
        D = 2**N
        xeb = float(D * (c * p_shot).sum() / tot - 1)
        xeb_ideal = float(D * (probs**2).sum() - 1)
        var = float((c * (D * p_shot) ** 2).sum() / tot - (xeb + 1) ** 2)
        all_ham = np.bitwise_count(np.arange(D, dtype=np.int64) ^ int(x, 2)).astype(float)
        out.update(exact_p_input=float(probs[int(x, 2)]), exact_hamming=float((probs * all_ham).sum()),
                   xeb=xeb, xeb_ideal=xeb_ideal, xeb_err=math.sqrt(max(var, 0) / tot))
    return out
