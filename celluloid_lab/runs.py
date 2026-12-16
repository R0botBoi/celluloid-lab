"""Runs: one user action (store, retrieve, token network, influence probe) = one run directory under runs/.

A run moves through stages, driven by a background worker thread:

    prepare  -> local work (stored states, exact cross-checks) and the list of cloud job specs
    submit   -> every job spec is compiled and sent to Pasqal Cloud's remote emu-sv
    wait     -> jobs are polled until they end; the measured bitstrings are saved per job
    analyze  -> the kind's analysis turns the shots into results
    done / failed / cancelled

Nothing is ever filled in locally in place of a cloud result: if a job fails, or the cloud ignores the job's
configuration (detected from the number of shots and the evaluation times it returns), the run fails and says so.
A cloud that is briefly unreachable does not fail a run: submissions and status requests are retried with
backoff (see Worker). Runs survive a server restart: the worker picks up any run that is not finished and
re-attaches to its jobs.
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

POLL_SECONDS = 6.0  # between status requests for one job
TICK_SECONDS = 2.0
POLL_BACKOFF_MAX = 120.0  # longest wait between status requests while Pasqal Cloud does not answer
POLL_GIVE_UP_SECONDS = 20 * 60.0  # a run fails after this long without an answer about one of its jobs
SUBMIT_ATTEMPTS = 4  # tries per job when a submission fails transiently
SUBMIT_BACKOFF = (15.0, 60.0, 180.0)  # seconds before the 2nd, 3rd and 4th try
MAX_CONFIG_BYTES = 125_000  # Pasqal Cloud rejects (or silently replaces) larger emu-sv configurations
ACTIVE = ("queued", "running")
FINISHED = ("DONE", "ERROR", "CANCELED", "CANCEL REQUESTED")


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


def config_size(cfg) -> int:
    """Size of the serialized emu-sv configuration, which is what Pasqal Cloud limits."""
    return len(cfg.to_abstract_repr())


# -------------------------------------------------------------------------------------------------------
# worker
# -------------------------------------------------------------------------------------------------------


class Worker(threading.Thread):
    """Advances every active run; one thread, so local emulator work never runs twice at once.

    Failures are kept to the run they belong to, and the cloud gets time to recover:
    - a status request that fails is retried with backoff; a run fails only after POLL_GIVE_UP_SECONDS without
      an answer for one of its jobs, or when the cloud refuses the request (HTTP 4xx);
    - every job's configuration is checked before any job of the run is sent, so a run never stops half sent
      because of its size;
    - each job id is saved as soon as the job is submitted; a submission that fails transiently is retried
      (SUBMIT_BACKOFF), and a job that reached the job log just before the server stopped is re-attached, not
      sent again;
    - a run that fails or is cancelled asks the cloud to cancel its unfinished jobs.
    """

    def __init__(self, store: RunStore, kinds: dict, clock=time.time):
        super().__init__(daemon=True, name="celluloid-lab-worker")
        self.store = store
        self.kinds = kinds
        self.clock = clock
        self.stop_event = threading.Event()
        self.wake = threading.Event()
        self.next_poll: dict[str, float] = {}

    def run(self):  # noqa: D401 (thread entry point)
        while not self.stop_event.is_set():
            self.tick()
            self.wake.wait(TICK_SECONDS)
            self.wake.clear()

    def tick(self) -> None:
        """One pass over the active runs, oldest first."""
        for summary in reversed(self.store.list()):
            if summary["status"] not in ACTIVE:
                continue
            try:
                run = self.store.load(summary["id"])
                self.advance(run)
            except cloud.FATAL:
                raise
            except BaseException as exc:  # noqa: BLE001 (SDK errors derive from BaseException; keep the worker)
                try:
                    run = self.store.load(summary["id"])
                    self.fail(run, cloud.describe(exc, 500) if not isinstance(exc, cloud.CloudError) else str(exc),
                              traceback.format_exc())
                except cloud.FATAL:
                    raise
                except BaseException:  # noqa: BLE001
                    traceback.print_exc()

    def fail(self, run: dict, msg: str, tb: str = "") -> None:
        run["status"] = "failed"
        run["error"] = msg
        if tb:
            (self.store.root / run["id"] / "traceback.txt").write_text(tb, encoding="utf-8")
        self.store.log(run, "FAILED: " + msg)
        self.cancel_unfinished(run)

    def cancel_unfinished(self, run: dict) -> None:
        """Ask Pasqal Cloud to cancel the run's submitted jobs that have no results yet (best effort). Stops at the
        first request that does not get through, so an unreachable cloud does not hold up the worker."""
        todo = [j for j in run.get("jobs", [])
                if j.get("job_id") and not j.get("counts") and j.get("status") not in FINISHED]
        for i, job in enumerate(todo):
            try:
                cloud.cancel_job(job["job_id"])
                job["status"] = "CANCEL REQUESTED"
                self.store.log(run, f"job {job['n']}: cancellation requested on Pasqal Cloud")
            except cloud.CloudError as exc:
                if getattr(exc, "kind", None) == "permanent":  # e.g. the job ended meanwhile
                    self.store.log(run, f"job {job['n']}: not cancelled ({exc})")
                    continue
                left = ", ".join(str(j["n"]) for j in todo[i:])
                self.store.log(run, f"could not reach Pasqal Cloud to cancel job(s) {left} ({exc}); they may still "
                                    "run there")
                return

    def advance(self, run: dict) -> None:
        kind = self.kinds[run["kind"]]
        if (self.store.root / run["id"] / "CANCEL").exists():
            run["status"] = "cancelled"
            self.store.log(run, "cancelled by the user")
            self.cancel_unfinished(run)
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
            if not self.submit_jobs(run):
                return
            run["stage"] = "wait"
            self.store.save(run)
        if run["stage"] == "wait":
            if not self.poll_jobs(run):
                return
            run["stage"] = "analyze"
            self.store.save(run)
        if run["stage"] == "analyze":
            self.store.log(run, "analysing the measured shots")
            run = self.store.load(run["id"])
            run["results"] = kind.analyze(self.store, run)
            run["stage"] = "done"
            run["status"] = "done"
            self.store.log(run, "done")

    # submit ------------------------------------------------------------------------------------------
    def submit_jobs(self, run: dict) -> bool:
        """Send the run's jobs that have no job id yet. False while a submission waits for its retry."""
        built = {}
        if not run.get("configs_checked"):
            for job in run["jobs"]:
                if job["job_id"]:
                    continue
                built[job["n"]] = build_job(self.store, run, job["spec"])
                size = config_size(built[job["n"]][1])
                if size > MAX_CONFIG_BYTES:
                    raise cloud.CloudError(
                        f"job {job['n']}: configuration is {size / 1e3:.0f} kB; Pasqal Cloud rejects configurations "
                        f"above about {MAX_CONFIG_BYTES / 1e3:.0f} kB (dense states of more than "
                        f"{physics.CLOUD_STATE_MAX_ATOMS} atoms). Nothing was sent.")
                job["config_bytes"] = size
            run["configs_checked"] = True
            self.store.save(run)
        for job in run["jobs"]:
            if job["job_id"]:
                continue
            spec = job["spec"]
            now = self.clock()
            if now < job.get("next_submit", 0):
                return False
            # Sent before, but its id never reached run.json (the server stopped, or the caller stopped waiting
            # and the submission completed later): re-attach instead of sending it twice.
            rec = cloud.find_submitted(run["id"], job["n"])
            if rec:
                job.update(job_id=rec["job_id"], batch_id=rec["batch_id"], status="SUBMITTED",
                           submitted=rec.get("submitted"))
                job.pop("next_submit", None)
                job.pop("submit_error", None)
                self.store.log(run, f"job {job['n']} ({spec['label']}) re-attached to {rec['job_id']}, found in the "
                                    "cloud job log")
                continue
            compiled, cfg = built.pop(job["n"], None) or build_job(self.store, run, spec)
            job["submit_attempts"] = job.get("submit_attempts", 0) + 1
            try:
                rec = cloud.submit(compiled, cfg, label=f"celluloid-lab {run['id']} {spec['label']}",
                                   run_id=run["id"], job_n=job["n"])
            except cloud.CloudRequestError as exc:
                n_try = job["submit_attempts"]
                if exc.kind != "transient" or n_try >= SUBMIT_ATTEMPTS:
                    why = "" if exc.kind == "transient" else " (retrying cannot help)"
                    raise cloud.CloudError(f"job {job['n']} could not be sent to Pasqal Cloud after {n_try} "
                                           f"attempt(s){why}: {exc}") from exc
                wait = SUBMIT_BACKOFF[min(n_try - 1, len(SUBMIT_BACKOFF) - 1)]
                job.update(status="SUBMIT RETRY", next_submit=now + wait, submit_error=str(exc))
                self.store.log(run, f"job {job['n']}: {exc}; trying again in {wait:.0f} s "
                                    f"(attempt {n_try} of {SUBMIT_ATTEMPTS})")
                return False
            job.update(job_id=rec["job_id"], batch_id=rec["batch_id"], status="SUBMITTED",
                       submitted=rec["submitted"], duration_ns=compiled.duration_ns)
            job.pop("next_submit", None)
            job.pop("submit_error", None)
            # saved at once: a later failure or a restart keeps this job id
            self.store.log(run, f"job {job['n']} ({spec['label']}) sent to Pasqal Cloud emu-sv: "
                                f"{rec['job_id']} ({compiled.duration_ns} ns sequence, {spec['shots']} shots)")
        return True

    # wait --------------------------------------------------------------------------------------------
    def poll_jobs(self, run: dict) -> bool:
        """Poll the run's jobs that have no results yet. True when every job has its shots."""
        pending = 0
        for job in run["jobs"]:
            if job["counts"]:
                continue
            key = job["job_id"]
            now = self.clock()
            if now < self.next_poll.get(key, 0):
                pending += 1
                continue
            try:
                status, results = cloud.poll(job["job_id"], job["batch_id"])
            except cloud.CloudRequestError as exc:
                self.poll_failed(run, job, exc, now)
                pending += 1
                continue
            self.next_poll[key] = now + POLL_SECONDS
            if job.get("poll_errors"):
                self.store.log(run, f"job {job['n']}: Pasqal Cloud answers again (after {job['poll_errors']} failed "
                                    "status request(s))")
                for k in ("poll_errors", "poll_error", "poll_failing_since"):
                    job.pop(k, None)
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
        return pending == 0

    def poll_failed(self, run: dict, job: dict, exc: cloud.CloudRequestError, now: float) -> None:
        """A status request failed: back off and retry, unless the cloud refused it or it has failed too long."""
        since = job.get("poll_failing_since") or now
        n_err = job.get("poll_errors", 0) + 1
        job.update(poll_errors=n_err, poll_error=str(exc), poll_failing_since=since)
        down = now - since
        if exc.kind == "permanent":
            raise cloud.CloudError(f"job {job['n']}: Pasqal Cloud refused the status request: {exc}") from exc
        if down >= POLL_GIVE_UP_SECONDS:
            raise cloud.CloudError(f"job {job['n']}: no answer from Pasqal Cloud for {down / 60:.0f} min "
                                   f"({n_err} failed status requests; last: {exc}). The job may still finish on "
                                   f"the cloud: its id is {job['job_id']}.") from exc
        delay = min(POLL_SECONDS * 2 ** n_err, POLL_BACKOFF_MAX)
        self.next_poll[job["job_id"]] = now + delay
        if n_err >= 2:
            cloud.reset_connection()  # log in again on the next request
        if n_err == 1 or n_err % 5 == 0:
            self.store.log(run, f"job {job['n']}: {exc}; retrying in {delay:.0f} s (gives up after "
                                f"{POLL_GIVE_UP_SECONDS / 60:.0f} min without an answer)")
        self.store.save(run)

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
