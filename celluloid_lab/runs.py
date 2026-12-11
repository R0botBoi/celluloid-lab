"""Runs: one user action (store, retrieve, token network, influence probe) = one run directory under runs/.

A run moves through stages, driven by a background worker thread:

    prepare  -> local work (stored states, exact cross-checks) and the list of cloud job specs
    submit   -> every job spec is compiled and sent to Pasqal Cloud's remote emu-sv
    wait     -> jobs are polled until they end; the measured bitstrings are saved per job
    analyze  -> the kind's analysis turns the shots into results
    done / failed / cancelled

Nothing is ever filled in locally in place of a cloud result: if a job fails, or the cloud ignores the job's
configuration (detected from the number of shots and the evaluation times it returns), the run fails and says so.
Runs survive a server restart: the worker picks up any run that is not finished and re-attaches to its jobs.
"""

from __future__ import annotations

import json
import os
import secrets
import threading
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

from . import cloud, physics

POLL_SECONDS = 6.0
TICK_SECONDS = 2.0
ACTIVE = ("queued", "running")


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class RunStore:
    def __init__(self, root: Path):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()

    # files -----------------------------------------------------------------------------------------
    def dir(self, run_id: str) -> Path:
        if not run_id or any(c in run_id for c in "/\\.") or not (self.root / run_id).is_dir():
            raise KeyError(run_id)
        return self.root / run_id

    def create(self, kind: str, params: dict, parent: str | None = None, title: str = "") -> dict:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        run_id = f"{stamp}-{kind}-{secrets.token_hex(2)}"
        (self.root / run_id).mkdir(parents=True)
        run = dict(id=run_id, kind=kind, title=title, created=now_iso(), updated=now_iso(), status="queued",
                   stage="prepare", params=params, parent=parent, log=[], jobs=[], summary={}, results=None,
                   error=None)
        self.log(run, "run created; waiting for the worker")
        return run

    def save(self, run: dict) -> None:
        run["updated"] = now_iso()
        path = self.root / run["id"] / "run.json"
        tmp = path.with_suffix(".tmp")
        with self.lock:
            tmp.write_text(json.dumps(run, indent=1, default=_json_default), encoding="utf-8")
            os.replace(tmp, path)

    def load(self, run_id: str) -> dict:
        path = self.dir(run_id) / "run.json"
        with self.lock:
            return json.loads(path.read_text(encoding="utf-8"))

    def list(self) -> list[dict]:
        out = []
        for p in sorted(self.root.glob("*/run.json"), reverse=True):
            try:
                with self.lock:
                    r = json.loads(p.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            out.append({k: r.get(k) for k in ("id", "kind", "title", "created", "updated", "status", "stage",
                                               "parent", "error")} | {"n_jobs": len(r.get("jobs", []))})
        return out

    def log(self, run: dict, msg: str) -> None:
        run.setdefault("log", []).append([now_iso(), msg])
        self.save(run)

    # arrays ------------------------------------------------------------------------------------------
    def save_array(self, run: dict, name: str, arr) -> str:
        np.save(self.root / run["id"] / f"{name}.npy", np.asarray(arr))
        return f"{name}.npy"

    def load_array(self, run_id: str, name: str) -> np.ndarray:
        return np.load(self.dir(run_id) / name)

    def save_counts(self, run: dict, n: int, counts: dict) -> str:
        name = f"job{n}_counts.json"
        (self.root / run["id"] / name).write_text(json.dumps({str(t): c for t, c in counts.items()}),
                                                   encoding="utf-8")
        return name

    def load_counts(self, run_id: str, name: str) -> dict[float, dict[str, int]]:
        raw = json.loads((self.dir(run_id) / name).read_text(encoding="utf-8"))
        return {float(t): c for t, c in raw.items()}


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(type(o).__name__)


# -------------------------------------------------------------------------------------------------------
# job specs -> compiled sequence + emu-sv configuration
# -------------------------------------------------------------------------------------------------------


def job_spec(role: str, label: str, coords, omega: float, delta: float, steps: float, fracs, shots: int,
             init_bits: str | None = None, init_state: str | None = None, block: int | None = None,
             delta_rev: float | None = None, omega_rev: float | None = None, steps_rev: float | None = None) -> dict:
    return dict(role=role, label=label, block=block, coords=np.asarray(coords).round(9).tolist(), omega=omega,
                delta=delta, steps=steps, delta_rev=delta_rev, omega_rev=omega_rev, steps_rev=steps_rev,
                fracs=[round(float(f), 6) for f in fracs], shots=int(shots), init_bits=init_bits,
                init_state=init_state)


def compile_spec(spec: dict) -> physics.Compiled:
    return physics.build_sequence(np.asarray(spec["coords"]), spec["omega"], spec["delta"], spec["steps"],
                                  spec.get("delta_rev"), spec.get("omega_rev"), spec.get("steps_rev"))


def build_job(store: RunStore, run: dict, spec: dict):
    import emu_sv
    from pulser.backend import BitStrings

    compiled = compile_spec(spec)
    if spec.get("init_bits") is not None:
        init = physics.product_state(spec["init_bits"])
    else:
        init = physics.dense_state(store.load_array(run["id"], spec["init_state"]))
    cfg = emu_sv.SVConfig(observables=[BitStrings(num_shots=spec["shots"], evaluation_times=spec["fracs"])],
                          dt=1.0, initial_state=init, log_level=40)
    return compiled, cfg


# -------------------------------------------------------------------------------------------------------
# worker
# -------------------------------------------------------------------------------------------------------


class Worker(threading.Thread):
    """Advances every active run; one thread, so local emulator work never runs twice at once."""

    def __init__(self, store: RunStore, kinds: dict):
        super().__init__(daemon=True, name="celluloid-lab-worker")
        self.store = store
        self.kinds = kinds
        self.stop_event = threading.Event()
        self.wake = threading.Event()
        self.last_poll: dict[str, float] = {}

    def run(self):  # noqa: D401 (thread entry point)
        while not self.stop_event.is_set():
            for summary in reversed(self.store.list()):  # oldest first
                if summary["status"] not in ACTIVE:
                    continue
                try:
                    run = self.store.load(summary["id"])
                    self.advance(run)
                except Exception as exc:  # a failing run must not stop the worker
                    try:
                        run = self.store.load(summary["id"])
                        self.fail(run, f"{exc.__class__.__name__}: {exc}", traceback.format_exc())
                    except Exception:
                        pass
            self.wake.wait(TICK_SECONDS)
            self.wake.clear()

    def fail(self, run: dict, msg: str, tb: str = "") -> None:
        run["status"] = "failed"
        run["error"] = msg
        if tb:
            (self.store.root / run["id"] / "traceback.txt").write_text(tb, encoding="utf-8")
        self.store.log(run, "FAILED: " + msg)

    def advance(self, run: dict) -> None:
        kind = self.kinds[run["kind"]]
        if (self.store.root / run["id"] / "CANCEL").exists():
            for job in run.get("jobs", []):
                if job.get("job_id") and not job.get("counts"):
                    try:
                        cloud.connection().cloud_client.cancel_job(job["job_id"])
                        job["status"] = "CANCEL REQUESTED"
                    except Exception as exc:
                        self.store.log(run, f"could not cancel job {job['n']} remotely: {exc}")
            run["status"] = "cancelled"
            self.store.log(run, "cancelled by the user")
            return
        if run["status"] == "queued":
            run["status"] = "running"
            self.store.save(run)
        if run["stage"] == "prepare":
            self.store.log(run, "preparing (register, sequences, local emu-sv work)")
            specs, summary = kind.prepare(self.store, run)
            run = self.store.load(run["id"])  # prepare may have logged
            run["summary"] = summary
            run["jobs"] = [dict(n=n, spec=s, job_id=None, batch_id=None, status="NOT SUBMITTED", submitted=None,
                                ended=None, counts=None) for n, s in enumerate(specs)]
            run["stage"] = "submit"
            self.store.log(run, f"prepared {len(specs)} cloud job(s)")
        if run["stage"] == "submit":
            for job in run["jobs"]:
                if job["job_id"]:
                    continue
                spec = job["spec"]
                compiled, cfg = build_job(self.store, run, spec)
                size = len(cfg.to_abstract_repr())
                if size > 125_000:
                    raise cloud.CloudError(f"job {job['n']}: configuration is {size / 1e3:.0f} kB; Pasqal Cloud "
                                           "rejects configurations above about 125 kB (dense states of more than "
                                           f"{physics.CLOUD_STATE_MAX_ATOMS} atoms)")
                rec = cloud.submit(compiled, cfg, label=f"celluloid-lab {run['id']} {spec['label']}")
                job.update(job_id=rec["job_id"], batch_id=rec["batch_id"], status="SUBMITTED",
                           submitted=rec["submitted"], config_bytes=size, duration_ns=compiled.duration_ns)
                self.store.log(run, f"job {job['n']} ({spec['label']}) sent to Pasqal Cloud emu-sv: "
                                    f"{rec['job_id']} ({compiled.duration_ns} ns sequence, {spec['shots']} shots)")
            run["stage"] = "wait"
            self.store.save(run)
        if run["stage"] == "wait":
            pending = 0
            for job in run["jobs"]:
                if job["counts"]:
                    continue
                key = job["job_id"]
                if time.time() - self.last_poll.get(key, 0) < POLL_SECONDS:
                    pending += 1
                    continue
                self.last_poll[key] = time.time()
                status, results = cloud.poll(job["job_id"], job["batch_id"])
                if status != job["status"]:
                    job["status"] = status
                    self.store.log(run, f"job {job['n']}: {status}")
                if status in ("ERROR", "CANCELED"):
                    raise cloud.CloudError(f"Pasqal Cloud reports job {job['n']} ({job['job_id']}) as {status}")
                if status == "DONE" and results is not None:
                    counts = cloud.bitstring_counts(results)
                    self.check_honoured(job, counts)
                    job["counts"] = self.store.save_counts(run, job["n"], counts)
                    job["ended"] = now_iso()
                    self.store.log(run, f"job {job['n']}: {sum(next(iter(counts.values())).values())} shots "
                                        f"received at {len(counts)} time(s)")
                else:
                    pending += 1
            self.store.save(run)
            if pending == 0:
                run["stage"] = "analyze"
                self.store.save(run)
        if run["stage"] == "analyze":
            self.store.log(run, "analysing the measured shots")
            run = self.store.load(run["id"])
            run["results"] = kind.analyze(self.store, run)
            run["stage"] = "done"
            run["status"] = "done"
            self.store.log(run, "done")

    @staticmethod
    def check_honoured(job: dict, counts: dict) -> None:
        """Pasqal Cloud has been seen to replace a configuration it cannot load by its default one (1000 shots at
        the end of the sequence, all atoms in the ground state). Shots and times are the tell-tale."""
        spec = job["spec"]
        want_t = sorted(round(f, 6) for f in spec["fracs"])
        got_t = sorted(counts)
        shots = [sum(c.values()) for c in counts.values()]
        if len(got_t) != len(want_t) or any(abs(a - b) > 1e-3 for a, b in zip(got_t, want_t)) or \
                any(s != spec["shots"] for s in shots):
            raise cloud.CloudError(
                f"Pasqal Cloud did not apply job {job['n']}'s configuration: asked {spec['shots']} shots at times "
                f"{want_t}, got {shots} shots at {got_t}. The result is discarded.")


def counts_to_bits(counts: dict[str, int]) -> np.ndarray:
    """{bitstring: count} -> (shots, N) uint8 array, one row per shot."""
    rows = []
    for b, c in counts.items():
        rows.extend([[int(ch) for ch in b]] * c)
    return np.array(rows, dtype=np.uint8)
