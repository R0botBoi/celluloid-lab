"""Rydberg QCA physics for the lab: registers, the P1 rule set, Pulser sequences and local emu-sv states.

Units are QoolQit's: nearest-neighbour spacing 1, so V_NN = 1, and (omega, delta) are the ratios Omega/V_NN and
Delta/V_NN. One QCA step is a time pi/omega. Hamiltonian (Pulser convention, global drive, phase 0):

    H = omega/2 sum_i X_i - delta sum_i n_i + sum_{i<j} n_i n_j / r_ij^6

Basis convention: qubit 0 is the most significant bit and '1' (or 'r') is the Rydberg state, the order of
Pulser's measured bitstrings.

Why the exact retrieval works: H is a real matrix in the computational basis, so U(t)* = U(-t). Running the
rule forward on the complex conjugate of a stored state therefore applies the time-reversed evolution, and the
measurement statistics are unchanged by a final conjugation. The Rydberg hardware has no native U(-t); the
conjugation stands in for the gate-based (or emulator) reversal of the roadmap's storage direction.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

# AnalogDevice's energy unit C6 / (5 um)^6 in rad/us. QoolQit's MockDevice is given the same unit, so one
# QoolQit time unit is 18.05 ns on both and the emulators' dt means the same thing.
ANALOG_ENERGY_UNIT = 55.406

# Largest register whose dense initial state Pasqal Cloud accepts. Measured 2026-12-11: a backend configuration
# of 121 kB (11 atoms, 2048 amplitudes at 7 significant digits) ran; 160 kB (11 atoms, full precision) and
# 247 kB (12 atoms) failed, and a 325 kB one was silently replaced by the default configuration.
CLOUD_STATE_MAX_ATOMS = 11
AMPLITUDE_DIGITS = 7

# Largest register for local exact cross-checks (dense state vector on this machine).
LOCAL_EXACT_MAX_ATOMS = 18

MAX_ATOMS = 25  # largest register sent to the cloud (P1 ran 25 atoms on remote emu-sv in about a minute)


# ---------------------------------------------------------------------------------------------------------
# rules
# ---------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Rule:
    name: str
    omega: float  # Omega / V_NN
    delta: float  # Delta / V_NN
    res: float = 1.0  # facilitation resonance (in V_NN) that the pi-phase echo reflects about
    c_over_v2: float = 0.0  # tuned echo offset in units of the register's second-largest coupling
    summary: str = ""

    def delta_rev(self, v2: float) -> float:
        """Detuning of the hardware pi-phase reverse leg (P1, report section 2)."""
        return 2 * self.res - self.delta + self.c_over_v2 * v2

    def as_dict(self) -> dict:
        return dict(name=self.name, omega=self.omega, delta=self.delta, res=self.res, c_over_v2=self.c_over_v2,
                    summary=self.summary)


# The P1 rule set (results/p1/selected_rules.json in the celluloid project).
RULES: dict[str, Rule] = {r.name: r for r in [
    Rule("edge", 1.0, 1.75, 1.0, 2,
         "Recommended storage rule. In the texture and near-Haar recovery band of every geometry; least damage "
         "spread and most noise-robust exact reversal there."),
    Rule("scrambler", 0.7, 1.25, 1.0, 4,
         "Most Haar-like rule on the ring: scrambles fastest, spreads damage fastest."),
    Rule("goldilocks", 0.1, 1.0, 1.0, 3,
         "Facilitation resonance Delta = V_NN, the analog of Hillberry et al.'s T6 rule (flip iff exactly one "
         "neighbour is excited). Frozen from all-ground: needs seeds."),
    Rule("reversible", 0.15, 2.0, 2.0, 1,
         "Two-neighbour facilitation. The only rule whose hardware pi-phase echo survives to 25 atoms "
         "(about 0.5-0.75 return probability)."),
    Rule("pxp", 0.2, 0.0, 0.0, 3,
         "Blockade (PXP, Hillberry T1). Regular baseline: grows antiferromagnetic texture from all-ground."),
]}

OMEGA_RANGE = (0.05, 2.0)
DELTA_RANGE = (-1.0, 4.0)
MAX_STEPS = 8


def resolve_rule(name: str | None, omega: float | None = None, delta: float | None = None) -> Rule:
    """A preset by name, or a custom rule from (omega, delta). Custom rules reflect the echo about the nearest
    facilitation resonance (0, 1 or 2 V_NN) with no tuned offset."""
    if name and name != "custom":
        if name not in RULES:
            raise ValueError(f"unknown rule {name!r}; presets: {', '.join(RULES)}")
        return RULES[name]
    if omega is None or delta is None:
        raise ValueError("a custom rule needs omega and delta")
    omega, delta = float(omega), float(delta)
    if not OMEGA_RANGE[0] <= omega <= OMEGA_RANGE[1]:
        raise ValueError(f"omega must lie in {OMEGA_RANGE} (units of V_NN)")
    if not DELTA_RANGE[0] <= delta <= DELTA_RANGE[1]:
        raise ValueError(f"delta must lie in {DELTA_RANGE} (units of V_NN)")
    res = float(min((0.0, 1.0, 2.0), key=lambda r: abs(r - delta)))
    return Rule("custom", omega, delta, res, 0.0, "Custom slider setting.")


# ---------------------------------------------------------------------------------------------------------
# registers
# ---------------------------------------------------------------------------------------------------------


@dataclass
class Register:
    """Atom positions in units of the nearest-neighbour spacing; spec like 'ring:10', 'chain:12', 'zigzag:12',
    'square:4x3' (columns x rows, atoms row-major)."""

    spec: str
    kind: str
    coords: np.ndarray
    shape: tuple = ()
    V: np.ndarray = field(init=False, repr=False)

    def __post_init__(self):
        self.coords = np.asarray(self.coords, dtype=float)
        r = np.linalg.norm(self.coords[:, None, :] - self.coords[None, :, :], axis=-1)
        with np.errstate(divide="ignore"):
            self.V = np.where(r > 0, 1.0 / np.where(r > 0, r, 1.0) ** 6, 0.0)
        self.dist = r

    @property
    def N(self) -> int:
        return len(self.coords)

    @property
    def v2(self) -> float:
        """Second-largest coupling (V_NNN on a chain), used by the echo offset."""
        vals = np.unique(np.round(self.V[np.triu_indices(self.N, 1)], 10))[::-1]
        return float(vals[1]) if len(vals) > 1 else 0.0

    def neighbours(self, tol: float = 1e-6) -> list[tuple[int, int]]:
        return [(i, j) for i in range(self.N) for j in range(i + 1, self.N) if abs(self.dist[i, j] - 1) < tol]

    def jittered(self, sigma: float, seed: int) -> "Register":
        """Same register with Gaussian position noise of std sigma (in spacings) per coordinate."""
        rng = np.random.default_rng(seed)
        return Register(self.spec + f"+jitter{sigma:g}", self.kind, self.coords + sigma * rng.standard_normal(
            self.coords.shape), self.shape)

    def as_dict(self) -> dict:
        return dict(spec=self.spec, kind=self.kind, N=self.N, shape=list(self.shape),
                    coords=[[round(float(x), 6), round(float(y), 6)] for x, y in self.coords],
                    neighbours=self.neighbours())


def ring_coords(N: int) -> np.ndarray:
    R = 1.0 / (2 * math.sin(math.pi / N))
    ang = 2 * math.pi * np.arange(N) / N
    return np.c_[R * np.cos(ang), R * np.sin(ang)]


def make_register(spec: str) -> Register:
    try:
        kind, size = spec.split(":")
        if kind == "square":
            lx, ly = (int(v) for v in size.lower().split("x"))
            if lx < 2 or ly < 2:
                raise ValueError
            xs, ys = np.meshgrid(np.arange(lx), np.arange(ly))
            reg = Register(spec, kind, np.c_[xs.ravel(), ys.ravel()].astype(float), (lx, ly))
        else:
            N = int(size)
            if N < 3:
                raise ValueError
            if kind == "ring":
                coords = ring_coords(N)
            elif kind == "chain":
                coords = np.c_[np.arange(N, dtype=float), np.zeros(N)]
            elif kind == "zigzag":  # triangular ladder: j couples equally to j+1 and j+2 (Hillberry F rules)
                coords = np.c_[np.arange(N) * 0.5, (np.arange(N) % 2) * math.sqrt(3) / 2]
            elif kind == "grid":  # near-square grid filled row-major; the last row may be partial
                lx = math.ceil(math.sqrt(N))
                coords = np.c_[np.arange(N) % lx, np.arange(N) // lx].astype(float)
            else:
                raise ValueError
            reg = Register(spec, kind, coords, (N,))
    except ValueError:
        raise ValueError(f"bad register spec {spec!r}: use ring:N, chain:N, zigzag:N, grid:N or square:LxxLy") \
            from None
    if reg.N > MAX_ATOMS:
        raise ValueError(f"{reg.N} atoms: the lab sends at most {MAX_ATOMS} atoms to the cloud")
    return reg


# ---------------------------------------------------------------------------------------------------------
# sequences
# ---------------------------------------------------------------------------------------------------------


def mock_device():
    """QoolQit MockDevice with AnalogDevice's energy unit: no hardware caps, same time scale."""
    import qoolqit as qq

    dev = qq.MockDevice()
    dev.set_energy_unit(ANALOG_ENERGY_UNIT)
    return dev


@dataclass
class Compiled:
    """What qoolqit's Local/RemoteEmulator needs (`compiled_sequence`) plus bookkeeping."""

    compiled_sequence: object  # pulser Sequence
    t_fwd: float  # QoolQit time units, after rounding the pulse to whole ns
    t_rev: float
    energy_unit: float  # rad/us per QoolQit energy unit
    duration_ns: int
    omega_rad_us: float
    delta_rad_us: float
    delta_rev_rad_us: float | None


def build_sequence(coords, omega: float, delta: float, steps: float, delta_rev: float | None = None,
                   omega_rev: float | None = None, steps_rev: float | None = None) -> Compiled:
    """Forward drive (omega, delta) for `steps` QCA steps; if delta_rev is given, append the hardware pi-phase
    reverse leg (|omega_rev| (default omega), delta_rev, phase pi) for steps_rev steps (default steps).

    QoolQit 1.4 compiles the forward drive (register scaling and unit conversion are QoolQit's); it cannot chain
    drives of different phase, so the reverse pulse is appended in Pulser directly."""
    import qoolqit as qq
    from pulser import Pulse
    from pulser.waveforms import ConstantWaveform

    t = steps * math.pi / omega
    reg = qq.Register.from_coordinates([tuple(map(float, c)) for c in coords])
    prog = qq.QuantumProgram(reg, qq.Drive(amplitude=qq.ConstantWaveform(t, omega),
                                           detuning=qq.ConstantWaveform(t, delta)))
    prog.compile_to(mock_device())
    seq = prog.compiled_sequence
    pulse = [s.type for s in seq._schedule["rydberg"].slots if isinstance(s.type, Pulse)][0]
    amp_phys = float(pulse.amplitude.samples[0])  # rad/us
    e_unit = amp_phys / omega
    dur_f = int(pulse.duration)  # ns
    t_fwd = dur_f * 1e-3 * e_unit
    total, t_r, dr_phys = dur_f, 0.0, None
    if delta_rev is not None:
        om_r = abs(omega if omega_rev is None else omega_rev)
        t_rev = (steps if steps_rev is None else steps_rev) * math.pi / om_r
        dur_r = int(round(t_rev / e_unit * 1e3))
        dr_phys = delta_rev * e_unit
        seq.add(Pulse(ConstantWaveform(dur_r, om_r * e_unit), ConstantWaveform(dur_r, dr_phys), phase=math.pi),
                "rydberg")
        t_r = dur_r * 1e-3 * e_unit
        total += dur_r
    return Compiled(seq, t_fwd, t_r, e_unit, total, amp_phys, delta * e_unit, dr_phys)


def hardware_note(omega: float, delta: float, steps: float, reg: Register | None = None) -> dict:
    """Could Pasqal's AnalogDevice run this rule? Picks the largest energy unit E (rad/us per V_NN) allowed by the
    amplitude cap, the detuning cap and the minimum atom distance, then checks the sequence duration."""
    from pulser.devices import AnalogDevice as D

    ch = D.channels["rydberg_global"]
    c6, r_min = float(D.interaction_coeff), float(D.min_atom_distance)
    e_dist = c6 / r_min**6
    e_amp = float(ch.max_amp) / omega
    e_det = float(ch.max_abs_detuning) / abs(delta) if delta else math.inf
    E = min(e_dist, e_amp, e_det)
    spacing = (c6 / E) ** (1 / 6)
    dur_us = steps * math.pi / omega / E
    max_us = D.max_sequence_duration * 1e-3
    out = dict(energy_unit=E, spacing_um=spacing, duration_us=dur_us, max_duration_us=max_us,
               limited_by=("amplitude" if E == e_amp else "detuning" if E == e_det else "atom distance"),
               max_steps=max_us * omega * E / math.pi, fits=dur_us <= max_us)
    if reg is not None:
        radius = float(np.max(np.linalg.norm(reg.coords - reg.coords.mean(axis=0), axis=1))) * spacing
        out["radius_um"] = radius
        out["fits"] = out["fits"] and radius <= float(D.max_radial_distance) and reg.N <= D.max_atom_num
    return out


# ---------------------------------------------------------------------------------------------------------
# states
# ---------------------------------------------------------------------------------------------------------


def bits_label(bits: str) -> str:
    """'0110' -> 'grrg' (Pulser eigenstate labels, 'r' = Rydberg)."""
    return bits.replace("1", "r").replace("0", "g")


def basis_labels(N: int) -> list[str]:
    return [format(i, f"0{N}b").replace("1", "r").replace("0", "g") for i in range(2**N)]


def product_state(bits: str):
    import emu_sv

    return emu_sv.StateVector.from_state_amplitudes(eigenstates=("r", "g"), amplitudes={bits_label(bits): 1.0})


def dense_state(vec: np.ndarray, digits: int | None = AMPLITUDE_DIGITS):
    """emu-sv state from a dense vector (qubit 0 = most significant bit), amplitudes rounded to `digits`
    significant digits so that the serialized configuration stays under Pasqal Cloud's size limit."""
    import emu_sv

    N = int(round(math.log2(len(vec))))
    vec = np.asarray(vec, dtype=complex)
    if digits:
        vec = round_sig(vec, digits)
    amps = {lab: complex(a) for lab, a in zip(basis_labels(N), vec) if a != 0}
    return emu_sv.StateVector.from_state_amplitudes(eigenstates=("r", "g"), amplitudes=amps)


def round_sig(vec: np.ndarray, digits: int) -> np.ndarray:
    def r(a):
        return np.array([float(f"{v:.{digits}g}") for v in a])

    return r(vec.real) + 1j * r(vec.imag)


def flip(vec: np.ndarray, atoms) -> np.ndarray:
    """Apply X on the given atoms (qubit 0 = most significant bit)."""
    N = int(round(math.log2(len(vec))))
    mask = 0
    for a in atoms:
        mask |= 1 << (N - 1 - int(a))
    return vec[np.arange(len(vec)) ^ mask]


def local_states(compiled: Compiled, init, fracs) -> list[np.ndarray]:
    """Run a compiled sequence on local emu-sv from `init` (an emu-sv state) and return the dense state at each
    evaluation time (fractions of the sequence duration)."""
    import emu_sv
    from pulser.backend import StateResult
    from qoolqit.execution import LocalEmulator

    cfg = emu_sv.SVConfig(observables=[StateResult(evaluation_times=list(fracs))], dt=1.0, initial_state=init,
                          log_level=40)
    res = LocalEmulator(backend_type=emu_sv.SVBackend, emulation_config=cfg).run(compiled).results()
    times = [float(t) for t in res.get_result_times("state")]
    out = []
    for f in fracs:
        t = min(times, key=lambda x: abs(x - f))
        out.append(res.get_result("state", t).data.detach().cpu().numpy().astype(complex))
    return out


def step_fracs(steps: int) -> list[float]:
    """Evaluation times of QCA steps 1..steps as fractions of a forward-only sequence."""
    return [k / steps for k in range(1, steps + 1)]


# ---------------------------------------------------------------------------------------------------------
# data <-> bits
# ---------------------------------------------------------------------------------------------------------


def text_to_bits(text: str) -> str:
    return "".join(format(b, "08b") for b in text.encode("utf-8"))


def bits_to_text(bits: str) -> str:
    bits = bits[: len(bits) - len(bits) % 8]
    data = bytes(int(bits[i:i + 8], 2) for i in range(0, len(bits), 8))
    return data.decode("utf-8", errors="replace")


def split_blocks(bits: str, N: int) -> list[str]:
    """Cut a bit string into N-bit blocks; the last one is padded with zeros."""
    blocks = [bits[i:i + N] for i in range(0, len(bits), N)] or ["0" * N]
    blocks[-1] = blocks[-1].ljust(N, "0")
    return blocks


def hamming(a: str, b: str) -> int:
    return sum(x != y for x, y in zip(a, b))
