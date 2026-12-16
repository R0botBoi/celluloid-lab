# Ce[]uloid lab

A user-testing front end for **Project Ce[]uloid**'s Rydberg quantum cellular automaton (QCA). Testers type an
input, choose a QCA rule and run it. Every run is compiled with QoolQit/Pulser and **sent to Pasqal Cloud's emu-sv
emulator**, and the page shows what comes back. There is no demo mode and no placeholder output: if the cloud fails,
the run fails and says why.

The lab covers both directions of the project:

- **Storing data.** Text or bits are written into the atoms, scrambled by a QCA rule that acts as the key, and
  measured. The data is then retrieved with the right key, a wrong key, damaged atoms or drifted atoms.
- **Token networks.** Each word of a sentence sits on one atom. A rule evolves the register, and the mutual
  information between the measured atoms becomes the links of a network between the words.

This is groundwork for user testing, not a product. It runs on your own computer, for one user at a time, with your
own Pasqal Cloud account.

![Store tab: a stored message, what a reader without the key sees, and retrievals](docs/img/store.png)

![Token network tab: links created by the goldilocks rule, cloud vs exact, influence probe](docs/img/network.png)

## Contents

1. [What you can do](#what-you-can-do)
2. [Quick start](#quick-start)
3. [Configuration](#configuration)
4. [Using the lab](#using-the-lab)
5. [How it works](#how-it-works)
6. [Limits](#limits)
7. [Reliability](#reliability)
8. [Verified results](#verified-results)
9. [HTTP API](#http-api)
10. [Repository layout](#repository-layout)
11. [Development and tests](#development-and-tests)
12. [Troubleshooting](#troubleshooting)
13. [Security and costs](#security-and-costs)
14. [Background and references](#background-and-references)
15. [License](#license)

## What you can do

The page has four tabs.

| Tab | What the tester does | What the physics does |
|---|---|---|
| **Store data** | Types a short text (or bits), picks a register and a key, and stores it. Then retrieves it with the right key, a wrong key, damaged atoms or drifted atoms. | The data is loaded into the atoms as the product state \|x⟩, scrambled by the key rule and measured on the cloud. Retrieval runs the time-reversed key on the cloud, or the hardware-native π-phase echo. |
| **Token network** | Types a sentence, picks which tokens are seeds, a layout and a rule. Can then probe one token's influence. | Each token is an atom. The rule evolves the register on the cloud. The mutual information between the tokens' measured atoms becomes the links of a network. |
| **Runs** | Sees every run with its status, and opens any of them again. | Each run is a folder on disk with its parameters, cloud job ids and raw bitstrings. |
| **How it works** | Reads a short explanation of the physics, in the page itself. | |

The top bar reports whether Pasqal Cloud credentials were found. **Test connection** logs in to Pasqal Cloud and
lists the devices your project can use, without submitting anything.

## Quick start

### Requirements

- Python 3.11 or newer. The lab was tested with Python 3.14 on Windows; the test suite also passes with Python 3.13
  on Linux.
- A Pasqal Cloud account whose project has emulator access: a username, a password and a project id.
- A current browser. The front end was tested in Chrome and Edge.
- Disk space for PyTorch, which emu-sv needs. On Linux, pip installs the CUDA build by default (about 5-6 GB in all).
  The lab does not need a GPU: to install the much smaller CPU build, run
  `pip install torch --index-url https://download.pytorch.org/whl/cpu` before installing the requirements.

### Install and start

Windows (PowerShell):

```powershell
git clone https://github.com/R0botBoi/celluloid-lab.git
cd celluloid-lab
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env
.venv\Scripts\python.exe -X utf8 -m celluloid_lab
```

macOS or Linux:

```bash
git clone https://github.com/R0botBoi/celluloid-lab.git
cd celluloid-lab
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env
.venv/bin/python -X utf8 -m celluloid_lab
```

Before you start the lab, put your Pasqal Cloud account in `.env` (the file is git-ignored):

```
PASQAL_USERNAME=you@example.com
PASQAL_PASSWORD=...
PASQAL_PROJECT_ID=...
```

Then open <http://127.0.0.1:8765> and press **Test connection** (top right). The `-X utf8` flag makes the console
print non-ASCII text correctly on Windows.

### A first session

1. **Store data**: keep the default text "Hi!", a ring of 10 atoms and the key *edge* × 4 steps. Press **Store on
   Pasqal Cloud**. The run sends one cloud job per 10-bit block (3 jobs here), and the page fills in as they finish.
2. Under **Retrieve**, use the same key with the *exact* method: the text comes back. Try a wrong key (for example
   *scrambler*), click an atom to damage it, or move the drift slider, and compare.
3. **Token network**: keep the example sentence, the *chain* layout and the rule *goldilocks*, and press **Run on
   Pasqal Cloud**. Step through the network, then select a token in the graph and probe its influence.

[docs/USER_TESTING.md](docs/USER_TESTING.md) has a full 30-40 minute session plan for testers.

## Configuration

All settings are environment variables. The three credentials can also be put in `.env` at the repository root; a
variable set in the environment takes precedence over `.env`.

| Variable | Default | What it does |
|---|---|---|
| `PASQAL_USERNAME` | (none) | Pasqal Cloud username. Required. |
| `PASQAL_PASSWORD` | (none) | Pasqal Cloud password. Required. |
| `PASQAL_PROJECT_ID` | (none) | Pasqal Cloud project the jobs are sent under. Required. |
| `CELLULOID_LAB_HOST` | `127.0.0.1` | Address the server listens on. Keep it local (see [Security and costs](#security-and-costs)). |
| `CELLULOID_LAB_PORT` | `8765` | Port the server listens on. |
| `CELLULOID_LAB_RUNS` | `./runs` | Folder that holds the runs and the cloud job log. |
| `CELLULOID_LAB_THREADS` | `2` | PyTorch threads for the local emu-sv work. |
| `CELLULOID_LAB_CLOUD_TIMEOUT` | `240` | Seconds the lab waits for any one Pasqal Cloud call before treating it as failed. |
| `PASQAL_CLOUD_HTTP_TIMEOUT` | `30` | Timeout, in seconds, of each HTTP request made by the pasqal-cloud SDK (read by the SDK itself). |

Credentials are read only from `.env` or the environment. They never reach the browser, and the API never returns
them.

## Using the lab

### Store data

1. **Data**: text (stored as its UTF-8 bytes) or a string of 0s and 1s. The page shows how many bits and blocks
   this makes.
2. **Register**: a ring, chain or zigzag ladder of 6-16 atoms, or a 3×3, 4×3 or 4×4 square. The data is cut into
   blocks of one bit per atom, and each block is one cloud job. A preview draws the register and says whether
   Pasqal's AnalogDevice could run this rule on it (see [Hardware note](#hardware-note)).
3. **Key**: one of the five preset rules, or a custom (Ω, Δ) from sliders, and a number of QCA steps (1-8).
4. **Measurement**: shots per job, 100-2000 (default 500).

Above the button, the form says how many cloud jobs the store will send, and how many each retrieval will add.

The results show, block by block and step by step:

- what a reader without the key decodes from the measurements (the most frequent outcome), with its bit errors;
- the probability that a shot equals the stored data, P(input);
- **Cloud shots vs stored state (XEB ratio)**: whether the cloud sampled the same quantum state the lab holds for
  retrieval. A ratio of 1 means it did.

### Retrieve

The retrieval panel sits below a stored run. It can be used as soon as the store run has prepared its register.

- **Method**:
  - *exact (time-reversed on the emulator)* sends the conjugated stored state to the cloud, which runs the key on
    it. This is offered for registers of up to 11 atoms.
  - *native π-phase echo* is what the Rydberg hardware itself can do: one cloud job runs the store leg and then a
    reverse leg with the laser phase flipped. It works on every register the lab can store, but only rules near a
    resonance reverse well.
- **Key**: the rule and steps used to undo the storage. They can differ from the store key, which is the point of
  trying a wrong key.
- **Damage** (exact only): click atoms to flip them in the stored state before retrieval.
- **Atom drift**: every atom moves by a Gaussian amount (0-5 % of the spacing in the page) between storing and
  retrieving.
- **Shots**: 100-2000.

The result shows the recovered text or bits, the bit errors, P(input) at every step of the reversal, and a second
estimate from the per-atom majority. All retrievals of a store are listed with it.

### Token network

1. **Tokens**: type a sentence; each word or number becomes one token, 3-25 tokens in all. Content words (3 letters
   or more and not on a short stop-word list) start as seeds, that is excited; click a token to toggle it.
2. **Layout**: chain (reading order), ring, zigzag ladder (token j couples equally to j+1 and j+2) or grid
   (row-major).
3. **Rule**: a preset or custom (Ω, Δ), and the number of steps.
4. **Measurement**: shots, 200-2000 (default 1000), and whether to also compute the exact network on local emu-sv
   (up to 18 atoms).

The result has a step slider and a **Links from** selector: the network measured on Pasqal Cloud, the exact
classical network, or the exact quantum (Rényi-2) network. For the chosen network it reports the number of links,
total mutual information, mean reach, clustering and disparity. With the exact layer on, it also states at every
step the largest deviation of the cloud activations from the exact ones, in units of shot noise, and the activation
chart shows the exact values as dots over the cloud's bars.

**Influence probe**: select a token in the graph and press **Probe the influence of …**. This sends one more cloud
job with that token's seed flipped. The page shows how much every other token's activation changes, with its
z-score; tokens with |z| ≥ 3 are within the token's reach. The network run must be done before it can be probed.

### Runs

The **Runs** tab lists every run, newest first, with its status. Clicking a run opens it in its tab; a retrieval
opens its store, and a probe opens its network. Each run also has an address that can be bookmarked:
`#store/<run id>` or `#network/<run id>`. While a run is active, its status card shows its stages, its cloud jobs and
a **Cancel run** button. The page updates by itself, and a run keeps going if you leave the page.

## How it works

The full physics and methods are in [docs/PROTOCOL.md](docs/PROTOCOL.md). In short:

### Model

Atoms sit at positions in units of the nearest-neighbour spacing, so the van der Waals coupling is V_ij = 1/r_ij⁶
and V_NN = 1. A global laser with Rabi frequency Ω and detuning Δ, both in units of V_NN, gives Pulser's
Hamiltonian:

    H = Ω/2 Σ_i X_i − Δ Σ_i n_i + Σ_{i<j} V_ij n_i n_j

One QCA step is a time π/Ω, and a rule is a pair (Ω, Δ). Programs are built in QoolQit and compiled for a device
with AnalogDevice's energy unit (55.406 rad/µs, so one time unit is 18.05 ns). The emulators run with a time step of
1 ns. In measured bitstrings, atom 0 is the most significant bit and 1 is the Rydberg state.

### Rules

The preset rules come from the project's P1 study of the (Ω, Δ) plane. Both values are in units of V_NN.

| Rule | Ω | Δ | Role |
|---|---|---|---|
| edge | 1.0 | 1.75 | Recommended storage rule: least damage spread and the most noise-robust exact reversal. |
| scrambler | 0.7 | 1.25 | Most Haar-like rule on the ring: scrambles fastest and spreads damage fastest. |
| goldilocks | 0.1 | 1.0 | Facilitation resonance Δ = V_NN, the analog of Hillberry et al.'s T6 rule. Frozen from all-ground, so it needs seeds. |
| reversible | 0.15 | 2.0 | Two-neighbour facilitation. The only rule whose hardware π-phase echo survives to 25 atoms. |
| pxp | 0.2 | 0.0 | Blockade (PXP, Hillberry's T1). A regular baseline that grows antiferromagnetic texture from all-ground. |

Custom rules take Ω in [0.05, 2] and Δ in [−1, 4]. Each preset also carries a tuned echo offset for the native
retrieval (listed in PROTOCOL); a custom rule's echo reflects about the nearest resonance (0, 1 or 2) with no
offset.

### Registers

The API names registers with a short spec: `ring:N`, `chain:N`, `zigzag:N` (triangular ladder), `grid:N` (near-square,
row-major, last row may be partial) or `square:<Lx>x<Ly>` such as `square:4x3`. N is at least 3, and a register has at
most 25 atoms.

### What runs where

| Step | Where | Why |
|---|---|---|
| Store: evolve each block under the key and measure after every step | **Pasqal Cloud emu-sv** | The record of what the register holds. |
| Store: hold the stored quantum state until retrieval | Local emu-sv (Pasqal's emulator, the same package) | The cloud returns measurements, never states. The cloud shots are checked against this state (the XEB ratio). |
| Retrieve, exact: run the key rule on the conjugated stored state | **Pasqal Cloud emu-sv** | H is real, so evolving conj(ψ) forward is exact time reversal. |
| Retrieve, native π-phase echo | **Pasqal Cloud emu-sv** (one job: store leg + reverse leg) | What the Rydberg hardware itself can do. |
| Token network: evolve and measure after every step | **Pasqal Cloud emu-sv** | The measured network. |
| Exact cross-checks (dashed or dotted lines, labelled "exact") | Local emu-sv | To show that the cloud results are the physics, not noise. |

### Storage

- **Encoding.** The data's bits are cut into N-bit blocks, one per register load; the last block is padded with
  zeros. Each block x is loaded as |x⟩.
- **Store.** The key evolves |x⟩ for s steps, and the cloud measures after every step. The same sequence runs on
  local emu-sv, which keeps the stored state ψ.
- **XEB check.** XEB = 2^N ⟨p(y)⟩ − 1 over the shots y, under the exact distribution p. The page shows the ratio
  of the measured XEB to its expected value. A ratio of 1 means the cloud sampled the state the lab holds.
- **Exact retrieval.** H is a real matrix, so U(t)* = U(−t). Running the key forward on conj(ψ) therefore gives
  exactly the statistics of the time-reversed evolution: with the right key, the result is |x⟩ with probability 1.
  The conjugated state goes to the cloud as the job's initial state, with amplitudes rounded to 7 significant digits.
  The conjugation is not a physical operation on Rydberg hardware, which cannot run time backwards. It stands in for
  the gate-based reversal of the roadmap's storage direction.
- **Native retrieval.** One cloud job loads |x⟩, runs the store rule for s steps, then runs a reverse leg with
  phase π and detuning Δ_rev = 2Δ_res − Δ + c·V2 (V2 is the register's second-largest coupling). It is exact only
  for nearest-neighbour couplings with Ω ≪ V; the 1/r⁶ tail breaks it elsewhere.
- **Damage and drift.** Damage applies X to chosen atoms of ψ before the conjugation. Drift displaces every
  coordinate of the retrieval register by a Gaussian amount with standard deviation σ (fixed seed 7).
- **Decoding.** Only the shots are used: the most frequent bitstring of each block, with the per-atom majority as a
  second estimate. The stored data is used only to score the result.

### Token networks

- **Activation** a_i: the fraction of shots in which token i is excited.
- **Links**: the mutual information of two tokens' measured bits, with the Miller-Madow bias correction. A link is
  kept only if it beats the 99th percentile of a null made of 40 shuffles of the same shots (each token's column
  shuffled independently, which keeps activations and destroys links).
- **Sign** of a link: the connected correlation ⟨n_i n_j⟩ − a_i a_j. Positive means the tokens fire together
  (facilitation), negative that they exclude each other (blockade).
- **Measures** on the kept network W: total MI, clustering C = tr(W³) / (Σ_jk (W²)_jk − tr(W²)), disparity
  (Hillberry et al. 2021) and mean reach in tokens.
- **Exact layer** (up to 18 atoms, local emu-sv): the exact activations, the exact classical MI network that the
  shots estimate, and the quantum Rényi-2 network of Hillberry et al.
- **Influence probe**: the change Δa_i in every token's activation when token j's seed is flipped, with
  z = Δa_i / (its standard error). With n tokens and S steps, about 0.0027·n·S false positives at |z| ≥ 3 are
  expected; the exact Δa shown alongside tells real reach from chance.

### Hardware note

The cloud runs an emulator, which has no hardware caps. For each rule and register, the page also reports whether
Pasqal's AnalogDevice could run it. It picks the largest energy unit E that the device allows,
E = min(C6/r_min⁶, Ω_max/Ω, Δ_max/|Δ|), and reports the atom spacing (C6/E)^(1/6), the sequence duration against the
6 µs limit, and the register radius against 38 µm.

## Limits

| Limit | Value | Reason |
|---|---|---|
| Exact retrieval | ≤ 11 atoms | Pasqal Cloud rejects, or silently replaces, a job configuration above about 125 kB, and a dense 12-atom state needs about 250 kB. Measured on 2026-12-11; see PROTOCOL. |
| Storage registers | ≤ 18 atoms (16 in the page) | The stored state is held as a dense vector by local emu-sv between store and retrieve. |
| Cloud runs | ≤ 25 atoms | The largest register the project has run on remote emu-sv (about a minute per job). |
| Blocks per store | ≤ 8 | So at most 8·N bits: 80 bits (10 ASCII characters) on a ring of 10. |
| Tokens | 3-25, each cut to 24 characters | One token per atom, and at most 25 atoms. |
| Exact network layer | ≤ 18 atoms | It needs the dense state vector on your computer. |
| Native echo local cross-check | ≤ 16 atoms | Above that, the native echo runs on the cloud without an exact comparison. |

Other ranges, set by the lab: 1-8 QCA steps per run; 100-2000 shots per job for store and retrieve (default 500)
and 200-2000 for networks (default 1000); drift 0-0.1 spacings in the API (0-5 % in the page).

## Reliability

### Run lifecycle

Every action (store, retrieve, network, probe) creates a run. A background worker moves it through its stages:

    queued → running (prepare → submit → wait → analyze) → done

- **prepare**: local work (stored states, exact cross-checks) and the list of cloud jobs.
- **submit**: every job is compiled and sent to Pasqal Cloud's remote emu-sv.
- **wait**: jobs are polled until they end, and the measured bitstrings are saved per job.
- **analyze**: the shots are turned into results.

A run that hits an error at any stage ends as *failed*, with the reason on its status card; a run the user cancels
ends as *cancelled*. Runs survive a server restart: on start, the worker picks up every run that is not finished and re-attaches to its
jobs.

### Checks on what the cloud returns

Nothing is ever filled in locally in place of a cloud result. If a job ends in ERROR or CANCELED, the run fails.
Every returned job is also checked against its request: if the shot count or the evaluation times differ, the cloud
did not apply the job's configuration, and the result is discarded with an error. This has happened (see PROTOCOL).

### When Pasqal Cloud is briefly unreachable

A run waits rather than failing, and its status card says so.

- A failed status request is retried with backoff (12 s, doubling to 2 min). The run fails only after 20 minutes
  without an answer about one of its jobs, or at once if the cloud refuses the request (an HTTP 4xx error).
- Every job's configuration size is checked before any job of the run is sent, so a run is never left half sent
  because of its size.
- Each job id is saved the moment the job is submitted. A submission that fails on the network is retried up to
  4 times (after 15 s, 1 min and 3 min).
- A job that reached the cloud job log (`runs/cloud_jobs.jsonl`) but not its run record is re-attached rather than
  sent again. This happens when the server stopped mid-submission, or when a slow submission completed late.
- A run that fails or is cancelled asks the cloud to cancel its unfinished jobs.
- Every cloud call has a deadline (`CELLULOID_LAB_CLOUD_TIMEOUT`, default 240 s), so a stalled connection cannot
  freeze the lab.

### What is kept on disk

Each run is a folder `runs/<run id>/`, named `<date>-<time>-<kind>-<4 hex digits>`:

| File | Contents |
|---|---|
| `run.json` | Parameters, stage, status, log, cloud job ids and statuses, summary, results and any error. |
| `job<n>_counts.json` | The bitstring counts Pasqal Cloud returned for job n, per evaluation time. |
| `block<b>_stored.npy` | Store runs: the stored state of block b, held for retrieval. |
| `block<b>_probs.npy` | The exact distributions from local emu-sv, per step, for the cross-checks. |
| `block<b>_init.npy` | Exact retrievals: the conjugated (and possibly damaged) state sent to the cloud. |
| `traceback.txt` | Failed runs: the Python traceback. |
| `CANCEL` | Written when a run is cancelled; the worker acts on it. |

`runs/cloud_jobs.jsonl` records every submission (job id, batch id, run, job number, label and time). The whole
`runs/` folder is git-ignored.

## Verified results

All of these ran on Pasqal Cloud emu-sv on 2026-12-11.

| Run | Result |
|---|---|
| store "Hi!" (ring of 10, key edge × 4 steps, 3 blocks) | After storing, 1.8 % of shots equal the input; a reader without the key decodes 17 of 24 bits wrong; cloud shots match the stored state (XEB ratio 0.99). |
| retrieve, exact, right key | "Hi!", 0 bit errors, P(input) = 1.000 in every block. |
| retrieve, exact, wrong key (scrambler) | 12 of 24 bits wrong. |
| retrieve, exact, right key, atom 3 flipped | "Hh�", P(input) 0.008-0.23 per block. |
| retrieve, exact, right key, 2 % atom drift | "Hi!" still decoded (P(input) 0.50-0.68 per shot; the most frequent outcome is right). |
| retrieve, native echo, edge key | Fails (P(input) ≈ 0), as P1 predicted. |
| store "QCA" (ring of 12, reversible × 1) + native echo | "QCA", 0 bit errors, P(input) 0.70 / 0.75 (exact 0.68 / 0.73). |
| token network, 11 tokens, chain, goldilocks × 4 | Cloud activations within 2.2 σ of exact at every step; 14-22 significant links. |
| influence probe "cat" | Reaches "sat" at step 1 (6 σ); the exact Δ agrees token by token. |

## HTTP API

The front end uses a small JSON API, which can also be scripted. Errors come back as HTTP 400 with
`{"detail": "..."}`; an unknown run id gives 404.

| Method and path | What it does |
|---|---|
| `GET /api/config` | Version, rule presets, ranges and limits, missing credentials, runs folder. |
| `POST /api/connection` | Logs in to Pasqal Cloud and lists the devices: `{"ok": true, "devices": [...]}`, or HTTP 502 with `{"ok": false, "detail": ...}`. |
| `GET /api/preview?register=&rule=&omega=&delta=&steps=` | Register drawing, emulated duration and hardware note, before anything is sent. |
| `POST /api/tokenize` | `{"text": ...}` → the tokens and their default seeds. |
| `POST /api/store` | Starts a store run; returns the new run. |
| `POST /api/retrieve` | Starts a retrieval of a store run. |
| `POST /api/network` | Starts a token-network run. |
| `POST /api/probe` | Starts an influence probe of a finished network run. |
| `GET /api/runs` | All runs, newest first (id, kind, title, status, stage, parent, error, number of jobs). |
| `GET /api/runs/{id}` | One run in full (the contents of its `run.json`). |
| `POST /api/runs/{id}/cancel` | Cancels a queued or running run. |

Request fields. A rule is given as `rule`, either a preset name or `"custom"` with `omega` and `delta`. `rule` has no
default: without it, the lab expects `omega` and `delta`.

| Endpoint | Fields (default) |
|---|---|
| store | `data_kind` (`"text"` or `"bits"`, default text), `data`, `register` (`"ring:10"`), `rule`, `steps` (4), `shots` (500) |
| retrieve | `store_id`, `method` (`"exact"` or `"native"`, default exact), `rule`, `steps` (4), `damage` (list of atom indices, exact only; empty), `drift` (0-0.1 spacings; 0), `drift_seed` (7), `shots` (500) |
| network | `text` or `tokens` (list), `seeds` (list of 0/1; content words), `layout` (`"chain"`), `rule`, `steps` (4), `shots` (1000), `exact` (true; ignored above 18 atoms) |
| probe | `network_id`, `token` (index of the token whose seed is flipped) |

Example: store "Hi!", wait for the run, then retrieve it with the right key.

```bash
curl -s -X POST http://127.0.0.1:8765/api/store -H "Content-Type: application/json" \
  -d '{"data_kind": "text", "data": "Hi!", "register": "ring:10", "rule": "edge", "steps": 4, "shots": 500}'
```

```bash
curl -s http://127.0.0.1:8765/api/runs/<run id>
```

```bash
curl -s -X POST http://127.0.0.1:8765/api/retrieve -H "Content-Type: application/json" \
  -d '{"store_id": "<run id>", "method": "exact", "rule": "edge", "steps": 4}'
```

## Repository layout

```
celluloid_lab/
  __main__.py   entry point: python -m celluloid_lab
  physics.py    registers, the P1 rule set, Pulser sequences, local emu-sv states, hardware feasibility
  cloud.py      Pasqal Cloud connection, submit, poll and cancel, with deadlines and error classification
  runs.py       run records on disk and the background worker (prepare, submit, wait, analyse, retries)
  storage.py    store and retrieve runs and their shot statistics
  network.py    token-network runs, the mutual-information network, influence probes
  server.py     FastAPI app: the JSON API and the static front end
web/            index.html, app.js, style.css (no build step)
tests/
  test_analysis.py   mutual information, shuffle null, exact networks, shot statistics, validation
  test_physics.py    registers, rules, exact reversal, damage, echo sequence, hardware note (local emu-sv)
  test_worker.py     the worker against a simulated, unreliable Pasqal Cloud
docs/
  PROTOCOL.md        physics and methods
  USER_TESTING.md    session guide for user testing
  img/               screenshots
runs/           created at run time: one folder per run (git-ignored)
```

## Development and tests

```bash
python -m pytest -q
```

The 39 tests run offline: none of them contacts Pasqal Cloud. `test_analysis.py` and `test_worker.py` need only
numpy and pytest, and the worker tests use a simulated cloud that fails in the ways the real one has (timeouts,
5xx and 4xx errors, SDK errors, late submissions). `test_physics.py` needs the full emulator stack from
`requirements.txt`.

The front end is plain JavaScript modules served as static files, with no build step. The server sends them with
`Cache-Control: no-cache`, so a page reload always gets the current version.

## Troubleshooting

| Symptom | What to do |
|---|---|
| The top bar says **credentials missing** | Fill in `.env` at the repository root (or set the variables), then restart the lab. |
| **Test connection** fails | Its message gives the reason. Check the username, password and project id, and that this computer can reach Pasqal Cloud. |
| A run fails with "Pasqal Cloud reports job n (…) as ERROR" | The job failed on the cloud. The run's log has the job id, which you can look up in your Pasqal Cloud account. |
| A run fails with "Pasqal Cloud did not apply job n's configuration" | The cloud ran something other than what was asked, so the result was discarded. Run it again; if it recurs, use a smaller register. |
| The *exact* retrieval method is greyed out | The register has more than 11 atoms. Use the native echo, or store on a smaller register. |
| The status card warns that Pasqal Cloud **has not answered** | The cloud is unreachable. The lab keeps retrying; after 20 minutes without an answer the run fails, and the lab asks the cloud to cancel its jobs. |
| A store on 14-18 atoms stays in *prepare* for a while | The stored state is computed on local emu-sv first. The worker does one thing at a time, so other runs pause meanwhile. `CELLULOID_LAB_THREADS` gives it more CPU threads. |
| "wait until the network run is done before probing it" | Probes compare against the finished network; wait for it to finish. |
| The port is already in use | Start with another `CELLULOID_LAB_PORT`. |

## Security and costs

- The lab listens on 127.0.0.1 only and has no login. Anyone who can reach it can send jobs that spend your Pasqal
  Cloud credits, so do not set `CELLULOID_LAB_HOST` to a public address.
- Every store, retrieval, network and probe sends real jobs to Pasqal Cloud: one job per block for store and
  retrieve, one job per network or probe. The page shows the number of jobs before you send them.
- `.env` is git-ignored. Do not commit it, and do not share the `runs/` folder if your run titles or data are
  private.

## Background and references

- Project Ce[]uloid, *Rydberg Generative QCA, Technical Roadmap & Protocol* (2026-12-06). The rule set is the
  result of the project's P1 study, which is in its research code and not in this repository.
- L. E. Hillberry et al., "Entangled quantum cellular automata, physical complexity, and Goldilocks rules",
  *Quantum Sci. Technol.* 6, 045017 (2021), [arXiv:2005.01763](https://arxiv.org/abs/2005.01763). The source of
  the T1 and T6 rules that pxp and goldilocks mirror, and of the clustering and disparity measures.
- Pasqal's open-source stack: [QoolQit](https://pypi.org/project/qoolqit/) (programs),
  [Pulser](https://pypi.org/project/pulser/) (sequences and devices), [emu-sv](https://pypi.org/project/emu-sv/)
  (the state-vector emulator) and [pasqal-cloud](https://pypi.org/project/pasqal-cloud/) (the cloud SDK). Versions
  are pinned in `requirements.txt`.

## License

MIT: see [LICENSE](LICENSE). The lab only lists its dependencies in `requirements.txt` and bundles none of them;
each keeps its own license when you install it. Pulser and pasqal-cloud are Apache 2.0. QoolQit and emu-sv are
under Pasqal's MIT-derived open-source license.

Running the lab uses your own Pasqal Cloud account, under Pasqal's terms of service.
