"""Pasqal Cloud: submit compiled sequences to the remote emu-sv backend and poll them.

Credentials come from environment variables or from `<repo root>/.env` (never from code or the browser):

    PASQAL_USERNAME=...
    PASQAL_PASSWORD=...
    PASQAL_PROJECT_ID=...

Every submitted job is appended to runs/cloud_jobs.jsonl (job id, batch id, run id, job number, label, time) so
that results can be fetched again later, and so that a job sent just before the server stopped is re-attached
rather than sent twice.

Every call to Pasqal Cloud goes through `guarded`. pasqal-cloud's HTTP errors (BatchFetchingError,
JobCancellingError, ...) derive from BaseException, not Exception, so ordinary `except Exception` handlers do not
see them. `guarded` turns any such failure into a CloudRequestError, an ordinary exception that says whether
retrying can help.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNS_DIR = Path(os.environ.get("CELLULOID_LAB_RUNS", ROOT / "runs"))
JOB_LOG = RUNS_DIR / "cloud_jobs.jsonl"
_KEYS = ("PASQAL_USERNAME", "PASQAL_PASSWORD", "PASQAL_PROJECT_ID")
_conn_lock = threading.Lock()
_log_lock = threading.Lock()
_conn = None

# Exceptions that must never be swallowed, whatever the call.
FATAL = (KeyboardInterrupt, SystemExit, GeneratorExit)
# HTTP statuses worth retrying: timeouts, rate limits and server-side failures.
_RETRY_STATUS = {408, 425, 429}
# Longest wait for one call to Pasqal Cloud. pasqal-cloud retries a failed request itself (up to 5 tries, 30 s
# HTTP timeout each), but its login and result downloads have no timeout, so a stalled connection could otherwise
# block the caller for good.
CALL_TIMEOUT = float(os.environ.get("CELLULOID_LAB_CLOUD_TIMEOUT", "240"))


class CloudError(RuntimeError):
    pass


class CloudRequestError(CloudError):
    """A request to Pasqal Cloud failed. `kind` says what retrying can do:

    transient  the request did not get through or the server failed (connection, timeout, HTTP 5xx, 408, 429)
    permanent  the cloud refused it (HTTP 4xx, or the login needs the user)
    unknown    anything else raised by the SDK
    """

    def __init__(self, what: str, exc: BaseException):
        self.kind = classify(exc)
        self.status_code = http_status(exc)
        super().__init__(f"{what} failed: {describe(exc)}")


def _chain(exc: BaseException):
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        yield exc
        exc = exc.__cause__ or exc.__context__


def http_status(exc: BaseException) -> int | None:
    """The HTTP status behind an SDK error, if any (pasqal-cloud wraps requests' HTTPError as the cause)."""
    for e in _chain(exc):
        code = getattr(getattr(e, "response", None), "status_code", None)
        if isinstance(code, int):
            return code
    return None


def classify(exc: BaseException) -> str:
    chain = list(_chain(exc))
    if any(c.__name__ == "LoginRequiredError" for e in chain for c in type(e).__mro__):
        return "permanent"
    code = http_status(exc)
    if code is not None:
        return "transient" if code >= 500 or code in _RETRY_STATUS else "permanent"
    names = {c.__name__ for e in chain for c in type(e).__mro__}
    if any(isinstance(e, (ConnectionError, TimeoutError)) for e in chain) or \
            names & {"ConnectionError", "Timeout", "ReadTimeout", "ConnectTimeout", "ChunkedEncodingError",
                     "ProtocolError", "MaxRetryError", "NewConnectionError", "RemoteDisconnected"}:
        return "transient"
    return "unknown"


def describe(exc: BaseException, limit: int = 300) -> str:
    """One line: the exception's class and the first line of its message (pasqal-cloud appends a JSON dump)."""
    msg = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
    text = f"{exc.__class__.__name__}: {msg}" if msg else exc.__class__.__name__
    return text if len(text) <= limit else text[: limit - 1] + "…"


def guarded(what: str, fn, *args, timeout: float | None = None, **kwargs):
    """Call fn; turn any failure other than KeyboardInterrupt / SystemExit into a CloudRequestError.

    With a timeout, fn runs in a helper thread and the caller stops waiting after `timeout` seconds (a transient
    CloudRequestError). The helper thread is left to finish on its own; it cannot be stopped."""
    if timeout is None:
        try:
            return fn(*args, **kwargs)
        except FATAL:
            raise
        except CloudError:
            raise
        except BaseException as exc:  # noqa: BLE001 (pasqal-cloud errors derive from BaseException)
            raise CloudRequestError(what, exc) from exc

    box: dict = {}

    def target():
        try:
            box["value"] = fn(*args, **kwargs)
        except BaseException as exc:  # noqa: BLE001 (handed to the caller below)
            box["error"] = exc

    helper = threading.Thread(target=target, daemon=True, name=f"pasqal-cloud: {what}")
    helper.start()
    helper.join(timeout)
    if helper.is_alive():
        raise CloudRequestError(what, TimeoutError(f"no answer within {timeout:.0f} s"))
    exc = box.get("error")
    if exc is None:
        return box["value"]
    if isinstance(exc, (*FATAL, CloudError)):
        raise exc
    raise CloudRequestError(what, exc) from exc


def _load_env() -> dict:
    vals = {k: os.environ.get(k) for k in _KEYS}
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip().strip('"').strip("'")
                if k in _KEYS and not vals.get(k):
                    vals[k] = v
    return vals


def missing_credentials() -> list[str]:
    vals = _load_env()
    return [k for k in _KEYS if not vals.get(k)]


def connection():
    """One authenticated PasqalCloudConnection per process."""
    global _conn
    with _conn_lock:
        if _conn is None:
            miss = missing_credentials()
            if miss:
                raise CloudError(f"missing Pasqal Cloud credentials: {', '.join(miss)} "
                                 f"(set them in {ROOT / '.env'} or the environment)")
            from pasqal_cloud import PasqalCloudConnection

            v = _load_env()
            _conn = guarded("logging in to Pasqal Cloud", PasqalCloudConnection, username=v["PASQAL_USERNAME"],
                            password=v["PASQAL_PASSWORD"], project_id=v["PASQAL_PROJECT_ID"])
        return _conn


def reset_connection() -> None:
    """Drop the cached connection, so that the next request logs in again. Takes no lock: a login stuck in a
    helper thread must not block the caller."""
    global _conn
    _conn = None


def check_connection() -> dict:
    """Authenticate and list the emulator device types the project can use."""
    conn = guarded("logging in to Pasqal Cloud", connection, timeout=CALL_TIMEOUT)
    try:
        specs = guarded("listing devices", conn.cloud_client.get_device_specs_dict, timeout=CALL_TIMEOUT)
        devices = sorted(specs)
    except CloudError as exc:  # the device list is informative only
        devices = [f"(device list unavailable: {exc})"]
    return dict(ok=True, devices=devices)


def submit(compiled, config, label: str, run_id: str | None = None, job_n: int | None = None) -> dict:
    """Submit one compiled sequence with an emu-sv configuration to Pasqal Cloud's remote emu-sv.

    The job log is written by the sending thread itself, so a submission that completes after the caller stopped
    waiting is still recorded, and `find_submitted` re-attaches it instead of sending the job again."""
    import pasqal_cloud as pc
    from qoolqit.execution import RemoteEmulator, get_batch_id

    def send():
        emu = RemoteEmulator(backend_type=pc.RemoteSVBackend, connection=connection(), emulation_config=config)
        job = emu.run(compiled)
        jid = job.job_id()
        rec = dict(job_id=str(jid() if callable(jid) else jid), batch_id=str(get_batch_id(job)), backend="sv",
                   run=run_id, job=job_n, label=label, submitted=datetime.now(timezone.utc).isoformat())
        log_submission(rec)
        return rec

    return guarded("submitting the job", send, timeout=CALL_TIMEOUT)


def log_submission(rec: dict) -> None:
    JOB_LOG.parent.mkdir(parents=True, exist_ok=True)
    with _log_lock, JOB_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")


def find_submitted(run_id: str, job_n: int) -> dict | None:
    """The job log's record of job `job_n` of run `run_id`, if it was submitted (the latest such record)."""
    if not JOB_LOG.exists():
        return None
    found = None
    with _log_lock:
        lines = JOB_LOG.read_text(encoding="utf-8").splitlines()
    for line in lines:
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if rec.get("run") == run_id and rec.get("job") == job_n and rec.get("job_id"):
            found = rec
    return found


def poll(job_id: str, batch_id: str):
    """(status name, Results or None). Status is PENDING, RUNNING, DONE, ERROR, CANCELED or PAUSED."""
    from qoolqit.execution import retrieve_remote_job

    def query():
        return retrieve_remote_job(connection(), job_id, batch_id=batch_id)._query_job_progress()

    status, results = guarded("asking Pasqal Cloud for the job's status", query, timeout=CALL_TIMEOUT)
    return status.name, results


def cancel_job(job_id: str) -> None:
    guarded("cancelling the job", lambda: connection().cloud_client.cancel_job(job_id), timeout=60)


def bitstring_counts(results) -> dict[float, dict[str, int]]:
    """{evaluation time (fraction of the sequence): {bitstring: count}} from a Results object."""
    out = {}
    for t in results.get_result_times("bitstrings"):
        out[round(float(t), 6)] = {str(k): int(v) for k, v in dict(results.get_result("bitstrings", t)).items()}
    return out
