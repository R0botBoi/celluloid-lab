# Ce[]uloid lab

A user-testing front end for **Project Ce[]uloid**'s Rydberg quantum cellular automaton (QCA). Testers type an
input, choose a QCA rule and run it. Every run is compiled with QoolQit/Pulser and **sent to Pasqal Cloud's emu-sv
emulator**. The page shows what comes back. There is no demo mode and no placeholder output: if the cloud fails, the
run fails and says why.

Two directions of the project:

| Tab | What the tester does | What the physics does |
|---|---|---|
| **Store data** | types a short text (or bits), picks a register and a key, stores it, then retrieves it with the right key, a wrong key, damaged atoms or drifted atoms | the data is loaded into the atoms as \|x⟩, scrambled by the key rule, measured on the cloud; retrieval runs the time-reversed key on the cloud (or the hardware-native π-phase echo) |
| **Token network** | types a sentence, picks which tokens are seeds, a layout and a rule, and can probe one token's influence | each token is an atom; the rule evolves the register on the cloud; the mutual information between the tokens' measured atoms becomes the links of a network |

This is groundwork for user testing, not a product: it runs locally, one user at a time, with your own Pasqal Cloud
account.

![Store tab: a stored message, what a reader without the key sees, and retrievals](docs/img/store.png)

![Token network tab: links created by the goldilocks rule, cloud vs exact, influence probe](docs/img/network.png)

## Quick start

Needs Python 3.11 or newer (tested on 3.14) and a Pasqal Cloud account with emulator access.

```powershell
git clone https://github.com/R0botBoi/celluloid-lab.git
cd celluloid-lab
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
copy .env.example .env          # then put your Pasqal Cloud username, password and project id in .env
.venv\Scripts\python.exe -X utf8 -m celluloid_lab
```

On macOS / Linux use `.venv/bin/python` and `cp`. Then open <http://127.0.0.1:8765> (tested in Chrome and Edge).
"Test connection" (top right) logs in to Pasqal Cloud without submitting anything.

- Settings: `CELLULOID_LAB_PORT` (default 8765), `CELLULOID_LAB_HOST` (default 127.0.0.1, do not expose it: anyone
  who can reach it spends your cloud credits), `CELLULOID_LAB_RUNS` (default `./runs`), `CELLULOID_LAB_THREADS`
  (torch threads for the local emu-sv work, default 2).
- Credentials are read from `.env` or the environment only. They never reach the browser and `.env` is git-ignored.

## What runs where

| Step | Where | Why |
|---|---|---|
| Store: evolve each block under the key and measure after every step | **Pasqal Cloud emu-sv** | the record of what the register holds |
| Store: hold the stored quantum state until retrieval | local emu-sv (Pasqal's emulator, same package) | the cloud returns measurements, never states. The cloud shots are checked against this state (linear cross-entropy, shown on the page) |
| Retrieve, exact: run the key rule on the conjugated stored state | **Pasqal Cloud emu-sv** | H is real, so evolving conj(ψ) forward is exact time reversal (see [docs/PROTOCOL.md](docs/PROTOCOL.md)) |
| Retrieve, native π-phase echo | **Pasqal Cloud emu-sv** (one job: store leg + reverse leg) | what the Rydberg hardware itself can do |
| Token network: evolve and measure after every step | **Pasqal Cloud emu-sv** | the measured network |
| Exact cross-checks (dashed / dotted, labelled "exact") | local emu-sv | to show the cloud results are the physics, not noise |

Limits, each with its reason:

- Exact retrieval: **≤ 11 atoms**. Pasqal Cloud rejects (or silently replaces) a job configuration above about
  125 kB, and a dense 12-atom state needs ~250 kB. Measured on 2026-12-11; details in docs/PROTOCOL.md.
- Storage registers: ≤ 18 atoms (the local emu-sv state). Cloud runs: ≤ 25 atoms. At most 8 blocks per store, 8 QCA
  steps per run.
- The lab checks every returned job: if the shot count or evaluation times differ from what was asked, the cloud did
  not apply the configuration and the result is discarded with an error. This has happened (see PROTOCOL).

When Pasqal Cloud is briefly unreachable, a run waits rather than failing, and the page says so:

- A failed status request is retried with backoff (12 s doubling to 2 min). The run fails only after 20 minutes
  without an answer about one of its jobs, or at once if the cloud refuses the request (HTTP 4xx).
- Every job's configuration size is checked before any job of the run is sent, so a run is never left half sent
  because of its size.
- Each job id is saved the moment the job is submitted. A submission that fails on the network is retried up to
  4 times (after 15 s, 1 min, 3 min). A job that reached the cloud job log (`runs/cloud_jobs.jsonl`) but not its run
  record, because the server stopped or a slow submission completed late, is re-attached rather than sent again.
- A run that fails or is cancelled asks the cloud to cancel its unfinished jobs.
- Every cloud call has a deadline (`CELLULOID_LAB_CLOUD_TIMEOUT`, default 240 s), so a stalled connection cannot
  freeze the lab.

## Verified on 2026-12-11 (all on Pasqal Cloud emu-sv)

| Run | Result |
|---|---|
| store "Hi!" (ring of 10, key edge × 4 steps, 3 blocks) | after storing, 1.8 % of shots equal the input; a reader without the key decodes 17 of 24 bits wrong; cloud shots match the stored state (XEB ratio 0.99) |
| retrieve, exact, right key | "Hi!", 0 bit errors, P(input) = 1.000 in every block |
| retrieve, exact, wrong key (scrambler) | 12 of 24 bits wrong |
| retrieve, exact, right key, atom 3 flipped | "Hh�", P(input) 0.008-0.23 per block |
| retrieve, exact, right key, 2 % atom drift | "Hi!" still decoded (P(input) 0.50-0.68 per shot; the most frequent outcome is right) |
| retrieve, native echo, edge key | fails (P(input) ≈ 0), as P1 predicted |
| store "QCA" (ring of 12, reversible × 1) + native echo | "QCA", 0 bit errors, P(input) 0.70 / 0.75 (exact 0.68 / 0.73) |
| token network, 11 tokens, chain, goldilocks × 4 | cloud activations within 2.2 σ of exact at every step; 14-22 significant links |
| influence probe "cat" | reaches "sat" at step 1 (6 σ); exact Δ agrees token by token |

## Repository

```
celluloid_lab/
  physics.py    registers, the P1 rule set, Pulser sequences, local emu-sv states, hardware feasibility
  cloud.py      Pasqal Cloud connection, submit, poll (credentials from .env)
  runs.py       run records on disk + the background worker (prepare, submit, wait, analyse)
  storage.py    store / retrieve runs and their shot statistics
  network.py    token network runs, mutual-information network, influence probes
  server.py     FastAPI app: JSON API + the static front end
web/            index.html, app.js, style.css (no build step)
tests/          offline tests (local emu-sv only, no cloud): python -m pytest -q
docs/           PROTOCOL.md (physics and methods), USER_TESTING.md (session guide), img/
runs/           created at run time: one folder per run with run.json, job ids and raw bitstrings (git-ignored)
```

API (all JSON): `GET /api/config`, `POST /api/connection`, `GET /api/preview`, `POST /api/tokenize`,
`POST /api/store`, `POST /api/retrieve`, `POST /api/network`, `POST /api/probe`, `GET /api/runs`,
`GET /api/runs/{id}`, `POST /api/runs/{id}/cancel`.

## Background

Project Ce[]uloid: *Rydberg Generative QCA, Technical Roadmap & Protocol* (2026-12-06). The rule set is the P1 result
(`P1_REPORT.md` in the project's research code, which is not part of this repository): goldilocks (0.1, 1),
scrambler (0.7, 1.25), edge (1, 1.75), reversible (0.15, 2) and pxp (0.2, 0) in (Ω/V_NN, Δ/V_NN). Edge is the
recommended storage rule; reversible is the only rule whose hardware π-phase echo survives to 25 atoms.

## License

MIT: see [LICENSE](LICENSE). The lab only lists its dependencies in `requirements.txt` and bundles none of them;
each keeps its own license when you install it. Pulser and pasqal-cloud are Apache 2.0. QoolQit and emu-sv are
under Pasqal's MIT-derived open-source license.

Running the lab uses your own Pasqal Cloud account, under Pasqal's terms of service.
