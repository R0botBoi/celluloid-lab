"""Token networks: how a Rydberg QCA rule connects the tokens placed on its atoms (generative direction).

Each token of the user's text sits on one atom, in reading order, on a chain, ring, zigzag ladder or grid.
A token starts excited (Rydberg, a "seed") or in the ground state; the user chooses which, with content words
as the default seeds. Pasqal Cloud's emu-sv evolves the register under a QCA rule and measures every atom after
each step. From those shots the lab builds the network the rule has created between the tokens:

    activation a_i      fraction of shots in which token i is excited
    link i-j            mutual information between the measured bits of tokens i and j (Miller-Madow corrected),
                        kept only if it beats the 99th percentile of a shuffle null (the same shots with every
                        token's column shuffled independently, which destroys links but keeps activations)
    sign of a link      sign of the connected correlation <n_i n_j> - a_i a_j: + the tokens tend to fire together
                        (facilitation), - they exclude each other (blockade)
    network measures    total MI, clustering and disparity (Hillberry et al. 2021, the "Goldilocks" complexity
                        measures, here on the measured classical network), and the mean reach of the links in
                        tokens

The Goldilocks papers define the network with the quantum (Renyi-2) mutual information of the state. Shots give
the classical mutual information of Z-basis outcomes instead, which is what a reader of the register can use.
For registers of up to 18 atoms the same evolution also runs on local emu-sv, which gives the exact activations,
the exact classical network and the quantum Renyi-2 network for comparison.

An influence probe (run kind "probe") reruns the same evolution with one token's seed flipped; the change in
every other token's activation, with its shot-noise z-score, shows the causal reach of that token under the rule.
"""

from __future__ import annotations

import math
import re

import numpy as np

from . import physics
from .runs import RunStore, counts_to_bits, job_spec

MIN_TOKENS, MAX_TOKENS = 3, physics.MAX_ATOMS
LAYOUTS = ("chain", "ring", "zigzag", "grid")
NULL_SHUFFLES = 40
NULL_QUANTILE = 0.99

STOPWORDS = set("""a an the and or but if then else of to in on at by for with from as into onto over under than
that this these those it its is are was were be been being am do does did have has had i you he she we they me him
her us them my your his our their not no so too very can could will would shall should may might must just there
here what which who whom whose when where why how all any each few more most other some such only own same s t
""".split())


def tokenize(text: str) -> list[str]:
    return re.findall(r"[\w'’-]+", text, flags=re.UNICODE)


def default_seeds(tokens: list[str]) -> list[int]:
    seeds = [int(len(t) >= 3 and t.lower() not in STOPWORDS) for t in tokens]
    if not any(seeds) and seeds:
        seeds[0] = 1
    return seeds


def token_register(layout: str, n: int) -> physics.Register:
    if layout not in LAYOUTS:
        raise ValueError(f"layout must be one of {', '.join(LAYOUTS)}")
    return physics.make_register(f"{layout}:{n}")


def validate_network(body: dict) -> dict:
    tokens = body.get("tokens") or tokenize(str(body.get("text", "")))
    tokens = [str(t)[:24] for t in tokens]
    if not MIN_TOKENS <= len(tokens) <= MAX_TOKENS:
        raise ValueError(f"need between {MIN_TOKENS} and {MAX_TOKENS} tokens (got {len(tokens)})")
    seeds = body.get("seeds")
    seeds = default_seeds(tokens) if seeds is None else [int(bool(s)) for s in seeds]
    if len(seeds) != len(tokens):
        raise ValueError("one seed value per token")
    layout = body.get("layout", "chain")
    reg = token_register(layout, len(tokens))
    rule = physics.resolve_rule(body.get("rule"), body.get("omega"), body.get("delta"))
    steps = int(body.get("steps", 4))
    if not 1 <= steps <= physics.MAX_STEPS:
        raise ValueError(f"steps must be between 1 and {physics.MAX_STEPS}")
    shots = int(body.get("shots", 1000))
    if not 200 <= shots <= 2000:
        raise ValueError("shots must be between 200 and 2000")
    exact = bool(body.get("exact", True)) and reg.N <= physics.LOCAL_EXACT_MAX_ATOMS
    return dict(text=str(body.get("text", " ".join(tokens))), tokens=tokens, seeds=seeds, layout=layout,
                register=reg.spec, rule=rule.as_dict(), steps=steps, shots=shots, exact=exact)


def validate_probe(body: dict, parent: dict) -> dict:
    if parent["kind"] != "network":
        raise ValueError("an influence probe needs a token-network run")
    j = int(body.get("token", -1))
    n = len(parent["params"]["tokens"])
    if not 0 <= j < n:
        raise ValueError(f"token index must be between 0 and {n - 1}")
    return dict(network_id=parent["id"], token=j)


# -------------------------------------------------------------------------------------------------------
# measured network
# -------------------------------------------------------------------------------------------------------


def pair_counts(bits: np.ndarray):
    b = bits.astype(np.int64)
    S = b.shape[0]
    c1 = b.sum(axis=0)
    n11 = b.T @ b
    n10 = c1[:, None] - n11
    n01 = c1[None, :] - n11
    n00 = S - n11 - n10 - n01
    return S, c1, (n00, n01, n10, n11)


def mutual_information(bits: np.ndarray, corrected: bool = True) -> np.ndarray:
    """Pairwise mutual information (bits) of the measured outcomes, (N, N), zero diagonal."""
    S, c1, cells = pair_counts(bits)
    p1 = c1 / S
    pa = {0: 1 - p1, 1: p1}
    mi = np.zeros((bits.shape[1],) * 2)
    for (a, b), n in zip(((0, 0), (0, 1), (1, 0), (1, 1)), cells):
        p = n / S
        q = pa[a][:, None] * pa[b][None, :]
        with np.errstate(divide="ignore", invalid="ignore"):
            term = np.where(p > 0, p * np.log2(np.where(p > 0, p, 1) / np.where(q > 0, q, 1)), 0.0)
        mi += term
    if corrected:  # Miller-Madow: (K_ij - K_i - K_j + 1) / (2 S ln 2), K = occupied cells
        k1 = (c1 > 0).astype(int) + (c1 < S).astype(int)
        kij = sum((n > 0).astype(int) for n in cells)
        mi = mi - (kij - k1[:, None] - k1[None, :] + 1) / (2 * S * math.log(2))
    np.fill_diagonal(mi, 0.0)
    return np.maximum(mi, 0.0)


def null_threshold(bits: np.ndarray, rng: np.random.Generator, shuffles: int = NULL_SHUFFLES,
                   q: float = NULL_QUANTILE) -> float:
    iu = np.triu_indices(bits.shape[1], 1)
    vals = [mutual_information(rng.permuted(bits, axis=0))[iu] for _ in range(shuffles)]
    return float(np.quantile(np.concatenate(vals), q))


def clustering(W: np.ndarray) -> float:
    W2 = W @ W
    den = W2.sum() - np.trace(W2)
    return float(np.trace(W2 @ W) / den) if den > 1e-15 else 0.0


def disparity(W: np.ndarray) -> float:
    rs = W.sum(axis=1)
    ok = rs > 1e-12
    return float(np.mean((W[ok] ** 2).sum(axis=1) / rs[ok] ** 2)) if ok.any() else 0.0


def token_distance(n: int, layout: str) -> np.ndarray:
    i = np.arange(n)
    d = np.abs(i[:, None] - i[None, :])
    return np.minimum(d, n - d) if layout == "ring" else d


def network_measures(W: np.ndarray, dist: np.ndarray) -> dict:
    iu = np.triu_indices(len(W), 1)
    w = W[iu]
    total = float(w.sum())
    return dict(links=int((w > 0).sum()), total_mi=total, clustering=clustering(W), disparity=disparity(W),
                mean_reach=float((w * dist[iu]).sum() / total) if total > 0 else 0.0,
                max_reach=int(dist[iu][w > 0].max()) if (w > 0).any() else 0)


def shot_network(counts: dict[str, int], layout: str, seed: int = 0) -> dict:
    bits = counts_to_bits(counts)
    S, N = bits.shape
    rng = np.random.default_rng(seed)
    a = bits.mean(axis=0)
    corr = (bits.T.astype(float) @ bits / S) - np.outer(a, a)
    mi = mutual_information(bits)
    thr = null_threshold(bits, rng)
    W = np.where(mi > thr, mi, 0.0)
    np.fill_diagonal(W, 0.0)
    dist = token_distance(N, layout)
    edges = [dict(i=int(i), j=int(j), mi=float(W[i, j]), corr=float(corr[i, j]))
             for i in range(N) for j in range(i + 1, N) if W[i, j] > 0]
    return dict(shots=S, activation=a.round(5).tolist(), activation_err=np.sqrt(a * (1 - a) / S).round(5).tolist(),
                threshold=thr, edges=edges, strength=W.sum(axis=1).round(5).tolist(),
                measures=network_measures(W, dist), mi=mi.round(5).tolist(), corr=corr.round(5).tolist())


# -------------------------------------------------------------------------------------------------------
# exact layer (local emu-sv state)
# -------------------------------------------------------------------------------------------------------


def exact_network(psi: np.ndarray, layout: str) -> dict:
    N = int(round(math.log2(len(psi))))
    T = psi.reshape((2,) * N)
    P = np.abs(T) ** 2
    a = np.array([np.moveaxis(P, i, 0).reshape(2, -1)[1].sum() for i in range(N)])
    cmi = np.zeros((N, N))
    qmi = np.zeros((N, N))
    s1 = np.zeros(N)
    for j in range(N):
        M = np.moveaxis(T, j, 0).reshape(2, -1)
        r = M @ M.conj().T
        s1[j] = -math.log2(max(float(np.vdot(r, r).real), 1e-300))
    for j in range(N):
        for k in range(j + 1, N):
            M = np.moveaxis(T, (j, k), (0, 1)).reshape(4, -1)
            r = M @ M.conj().T
            s2 = -math.log2(max(float(np.vdot(r, r).real), 1e-300))
            qmi[j, k] = qmi[k, j] = 0.5 * abs(s1[j] + s1[k] - s2)  # Renyi-2 MI / 2 (Hillberry Eq. 14)
            pj = np.real(np.diag(r)).reshape(2, 2)
            pa, pb = pj.sum(axis=1), pj.sum(axis=0)
            with np.errstate(divide="ignore", invalid="ignore"):
                v = np.where(pj > 1e-15, pj * np.log2(pj / np.outer(pa, pb)), 0.0)
            cmi[j, k] = cmi[k, j] = max(float(np.nansum(v)), 0.0)
    dist = token_distance(N, layout)
    return dict(activation=a.round(5).tolist(), classical_mi=cmi.round(5).tolist(),
                quantum_mi=qmi.round(5).tolist(), measures_classical=network_measures(cmi, dist),
                measures_quantum=network_measures(qmi, dist))


# -------------------------------------------------------------------------------------------------------
# run kinds
# -------------------------------------------------------------------------------------------------------


def _rule(d):
    return physics.Rule(d["name"], d["omega"], d["delta"], d["res"], d["c_over_v2"], d.get("summary", ""))


def _prepare(store: RunStore, run: dict, p: dict, seeds: list[int], label: str):
    reg = physics.make_register(p["register"])
    rule = _rule(p["rule"])
    compiled = physics.build_sequence(reg.coords, rule.omega, rule.delta, p["steps"])
    fracs = physics.step_fracs(p["steps"])
    x = "".join(map(str, seeds))
    exact = None
    if p["exact"]:
        states = physics.local_states(compiled, physics.product_state(x), fracs)
        exact = [exact_network(s, p["layout"]) for s in states]
        store.log(run, f"exact cross-check computed on local emu-sv ({reg.N} atoms, {len(states)} steps)")
    spec = job_spec(label, label, reg.coords, rule.omega, rule.delta, p["steps"], fracs, p["shots"], init_bits=x)
    from .storage import sequence_info

    summary = dict(register=reg.as_dict(), tokens=p["tokens"], seeds=seeds, input=x, sequence=sequence_info(compiled),
                   hardware=physics.hardware_note(rule.omega, rule.delta, p["steps"], reg), exact=exact)
    return [spec], summary


class Network:
    @staticmethod
    def prepare(store: RunStore, run: dict):
        p = run["params"]
        return _prepare(store, run, p, p["seeds"], "network")

    @staticmethod
    def analyze(store: RunStore, run: dict) -> dict:
        p, s = run["params"], run["summary"]
        job = run["jobs"][0]
        counts = store.load_counts(run["id"], job["counts"])
        per_step = []
        for k, t in enumerate(sorted(counts)):
            net = shot_network(counts[t], p["layout"], seed=k)
            if s.get("exact"):
                ex = s["exact"][k]
                diff = np.abs(np.array(net["activation"]) - np.array(ex["activation"]))
                err = np.maximum(np.array(net["activation_err"]), 1 / net["shots"])
                net["check"] = dict(max_abs_diff=float(diff.max()), max_z=float((diff / err).max()))
            per_step.append(net | dict(step=k + 1))
        return dict(steps=per_step)


class Probe:
    @staticmethod
    def prepare(store: RunStore, run: dict):
        parent = store.load(run["params"]["network_id"])
        p = parent["params"]
        seeds = list(p["seeds"])
        j = run["params"]["token"]
        seeds[j] = 1 - seeds[j]
        store.log(run, f"token {j} ({p['tokens'][j]!r}) seed flipped {p['seeds'][j]} -> {seeds[j]}")
        return _prepare(store, run, p, seeds, f"probe token {j}")

    @staticmethod
    def analyze(store: RunStore, run: dict) -> dict:
        parent = store.load(run["params"]["network_id"])
        if parent["status"] != "done":
            raise RuntimeError("the parent network run has no results yet; run the probe after it finishes")
        base = store.load_counts(parent["id"], parent["jobs"][0]["counts"])
        probe = store.load_counts(run["id"], run["jobs"][0]["counts"])
        j = run["params"]["token"]
        out = []
        for k, t in enumerate(sorted(probe)):
            bp, bb = counts_to_bits(probe[t]), counts_to_bits(base[sorted(base)[k]])
            ap, ab = bp.mean(axis=0), bb.mean(axis=0)
            se = np.sqrt(ap * (1 - ap) / len(bp) + ab * (1 - ab) / len(bb))
            d = ap - ab
            z = d / np.maximum(se, 1.0 / math.sqrt(len(bp) * len(bb)))
            row = dict(step=k + 1, activation=ap.round(5).tolist(), delta=d.round(5).tolist(), z=z.round(3).tolist())
            ex_p, ex_b = run["summary"].get("exact"), parent["summary"].get("exact")
            if ex_p and ex_b:
                row["exact_delta"] = (np.array(ex_p[k]["activation"]) - np.array(ex_b[k]["activation"])).round(5).tolist()
            sig = [i for i in range(len(d)) if i != j and abs(z[i]) >= 3]
            row["reached"] = sig
            out.append(row)
        return dict(token=j, steps=out)
