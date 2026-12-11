# Physics and methods

## Model

Atoms sit at positions r_i in units of the nearest-neighbour spacing, so the van der Waals coupling is
V_ij = 1 / r_ij^6 and V_NN = 1. A global laser with Rabi frequency Ω and detuning Δ (both in units of V_NN) gives
Pulser's Hamiltonian at phase 0:

    H = Ω/2 Σ_i X_i − Δ Σ_i n_i + Σ_{i<j} V_ij n_i n_j

One QCA step is a time π/Ω. A rule is a pair (Ω, Δ). The program is built in QoolQit (`QuantumProgram`, constant
drive for s·π/Ω) and compiled to a `MockDevice` that has AnalogDevice's energy unit (55.406 rad/µs, so one time unit
is 18.05 ns). That device has no hardware caps. The physics in units of V_NN is the same on any device, so the page
also reports whether AnalogDevice could run each rule (see *Hardware note*). Basis: qubit 0 is the most significant
bit and 1 is the Rydberg state, the order of Pulser's measured bitstrings. Emulator time step: dt = 1 ns.

Rule set (P1, `results/p1/selected_rules.json` in the research code):

| rule | Ω | Δ | Δ_res | echo offset c / V2 | role |
|---|---|---|---|---|---|
| edge | 1.0 | 1.75 | 1 | 2 | recommended storage rule |
| scrambler | 0.7 | 1.25 | 1 | 4 | most Haar-like |
| goldilocks | 0.1 | 1.0 | 1 | 3 | facilitation, Hillberry T6 analog |
| reversible | 0.15 | 2.0 | 2 | 1 | best hardware π-phase echo |
| pxp | 0.2 | 0.0 | 0 | 3 | blockade baseline |

Custom rules: Ω ∈ [0.05, 2], Δ ∈ [−1, 4]. The echo reflects about the nearest resonance (0, 1, 2) and has no tuned
offset.

## Storage

**Encoding.** The data's UTF-8 bytes (or raw bits) are cut into N-bit blocks, where N is the number of atoms. The
last block is zero-padded. Block x is loaded as the product state |x⟩.

**Store.** For each block, one cloud job evolves |x⟩ under the key (Ω, Δ) for s steps. `BitStrings` are measured
after each step, at times k/s of the sequence. The same sequence runs on local emu-sv with `StateResult`. That run
gives the stored state ψ = U(t)|x⟩ and the exact distributions p_k.

**Is the cloud running the same state?** The page shows the linear cross-entropy of the shots y under p_k:

    XEB = 2^N ⟨p_k(y)⟩_shots − 1,    expected value 2^N Σ p_k² − 1 if the shots come from p_k

The page shows the ratio and its standard error. A ratio of 1 means the cloud sampled the state that is being held.
On 2026-12-11 every block and step agreed within error.

**Exact retrieval.** The key holder needs U(−t). H is real in the computational basis, so U(t)* = U(−t), and

    U_key(t) conj(ψ) = conj( U_key(−t) ψ )

The computational-basis probabilities of a state and of its conjugate are equal. So running the key rule forward on
conj(ψ) gives exactly the measurement statistics of the time-reversed evolution. With the right key the result is
|x⟩ with probability 1.

The lab sends conj(ψ) to Pasqal Cloud as the job's initial state: an emu-sv `StateVector.from_state_amplitudes`,
amplitudes rounded to 7 significant digits. Evaluation times k/s show the data un-scrambling step by step. Optional
perturbations:
- *damage*: X on chosen atoms of ψ before conjugation;
- *drift*: the retrieval register is the stored one with every coordinate displaced by N(0, σ²) (fixed seed 7), i.e.
  the atoms moved between storing and retrieving.

The conjugation is not a physical operation on Rydberg hardware, which cannot run time backwards. It stands in for
the gate-based reversal of the roadmap's storage direction. The native echo is the hardware path.

**Native retrieval (π-phase echo).** A single cloud job:
1. loads |x⟩ and runs the store rule for s steps;
2. runs a reverse leg with phase π (so Ω → −Ω), the key's |Ω|, the detuning Δ_rev = 2 Δ_res − Δ + c·V2 (V2 = the
   register's second-largest coupling), for the key's number of steps.

It is exact only for nearest-neighbour couplings with Ω ≪ V. The 1/r^6 tail breaks it elsewhere (P1 report, §2).
Evaluation times cover both legs (f1 … fs, r1 … rs).

**Decoding** uses only the shots: the most frequent bitstring of each block. The per-atom majority is shown as a second
estimate. The stored data is used only to score: bit errors, P(input), mean Hamming distance.

### Pasqal Cloud limit found on 2026-12-11

Remote emu-sv honours a dense initial state only while the serialized backend configuration stays small. Each probe
job asked for a distinct number of shots, so the returned shot count shows whether the configuration was applied.

| atoms | amplitudes | config size | outcome |
|---|---|---|---|
| 8 | 256 complex | 20 kB | honoured |
| 9 | 512 complex | 40 kB | honoured |
| 10 | 1024 complex | 79 kB | honoured |
| 11 | 2048 complex, 7 digits | 121 kB | honoured |
| 11 | 2048 complex, full precision | 161 kB | job ERROR |
| 12 | 4096 complex, 7 digits | 247 kB | job ERROR |
| 12 | 4096 complex, full precision | 325 kB | job DONE, but run with the **default configuration** (1000 shots from \|g…g⟩); the counts fit \|g…g⟩ evolution with XEB 357 |

So exact retrieval is capped at 11 atoms. The lab refuses configurations over 125 kB. It also discards any result
whose shot count or evaluation times differ from the request. Rounding to 7 significant digits changes the
retrieval probability by less than 1e-9 (tested).

## Token networks

Each token sits on one atom, in reading order:
- chain: spacing 1 along a line;
- ring;
- zigzag ladder: positions (j/2, (j mod 2)·√3/2), so token j couples equally to j+1 and j+2, the geometry of the F
  rules;
- grid: near-square, row-major.

Seeds (excited at t = 0) default to content words: length ≥ 3 and not on a short stop-word list. Testers can toggle
any seed. One cloud job evolves the register for S steps and measures 200-2000 shots after each step.

From the shots at each step:
- **activation** a_i = fraction of shots with atom i excited, shown with its binomial standard error;
- **mutual information** I_ij of the two measured bits: the plug-in estimate minus the Miller-Madow bias
  (K_ij − K_i − K_j + 1) / (2 S ln 2), clipped at 0;
- **significance**: 40 shuffles of the same shots, each token's column permuted independently. This keeps the
  activations and destroys the links. A link is kept if I_ij exceeds the 99th percentile of the null values;
- **sign**: the connected correlation ⟨n_i n_j⟩ − a_i a_j, blue for + (fire together, facilitation) and red for −
  (exclude each other, blockade);
- **measures** on the kept, weighted network W:
  - total MI = Σ W_ij;
  - clustering C = tr(W³) / (Σ(W²) − tr(W²));
  - disparity Y = mean_i Σ_j W_ij² / (Σ_j W_ij)² (Hillberry et al. 2021);
  - mean reach = Σ W_ij |i − j| / Σ W_ij, the distance in tokens (cyclic on the ring).

**Exact layer** (≤ 18 atoms, local emu-sv, the same sequence):
- the exact activations;
- the exact classical MI of the Born distribution, which is the network the shots estimate;
- the quantum Rényi-2 network M_jk = |s_j + s_k − s_jk| / 2 of Hillberry et al.

The page states the largest deviation of the cloud activations from the exact ones, in units of shot noise.

**Influence probe.** One more cloud job with token j's seed flipped. For every token and step:
Δa_i = a_i(probe) − a_i(base), with z = Δa_i / √(a_p(1−a_p)/S_p + a_b(1−a_b)/S_b). Tokens with |z| ≥ 3 (other than j)
are inside j's reach, and the exact Δa is shown alongside. With n tokens and S steps, about n·S·0.0027 false positives
are expected; the exact dots tell real reach from chance.

## Hardware note

For a rule (Ω, Δ) and s steps, the lab picks the largest energy unit E (rad/µs per V_NN) that AnalogDevice allows:
E = min(C6 / r_min^6, Ω_max / Ω, Δ_max / |Δ|). Here C6 = 865723 rad·µm⁶/µs, r_min = 5 µm, Ω_max = 12.57 rad/µs and
Δ_max = 125.7 rad/µs. The note then reports:
- the spacing (C6 / E)^(1/6);
- the duration s·π/(Ω E), against the 6 µs sequence limit;
- the register radius, against 38 µm.
