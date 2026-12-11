"""Pasqal Cloud: submit compiled sequences to the remote emu-sv backend and poll them.

Credentials come from environment variables or from `<repo root>/.env` (never from code or the browser):

    PASQAL_USERNAME=...
    PASQAL_PASSWORD=...
    PASQAL_PROJECT_ID=...

Every submitted job is appended to runs/cloud_jobs.jsonl (job id, batch id, label, time) so that results can be
fetched again later.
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
_lock = threading.Lock()
_conn = None


class CloudError(RuntimeError):
    pass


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
    with _lock:
        if _conn is None:
            miss = missing_credentials()
            if miss:
                raise CloudError(f"missing Pasqal Cloud credentials: {', '.join(miss)} "
                                 f"(set them in {ROOT / '.env'} or the environment)")
            from pasqal_cloud import PasqalCloudConnection

            v = _load_env()
            _conn = PasqalCloudConnection(username=v["PASQAL_USERNAME"], password=v["PASQAL_PASSWORD"],
                                          project_id=v["PASQAL_PROJECT_ID"])
        return _conn


def check_connection() -> dict:
    """Authenticate and list the emulator device types the project can use."""
    conn = connection()
    try:
        specs = conn.cloud_client.get_device_specs_dict()
        devices = sorted(specs)
    except Exception as exc:  # the device list is informative only
        devices = [f"(device list unavailable: {exc.__class__.__name__})"]
    return dict(ok=True, devices=devices)


def submit(compiled, config, label: str) -> dict:
    """Submit one compiled sequence with an emu-sv configuration to Pasqal Cloud's remote emu-sv."""
    import pasqal_cloud as pc
    from qoolqit.execution import RemoteEmulator, get_batch_id

    conn = connection()
    emu = RemoteEmulator(backend_type=pc.RemoteSVBackend, connection=conn, emulation_config=config)
    job = emu.run(compiled)
    jid = job.job_id()
    rec = dict(job_id=str(jid() if callable(jid) else jid), batch_id=str(get_batch_id(job)), backend="sv",
               label=label, submitted=datetime.now(timezone.utc).isoformat())
    JOB_LOG.parent.mkdir(parents=True, exist_ok=True)
    with _lock, JOB_LOG.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
    return rec


def poll(job_id: str, batch_id: str):
    """(status name, Results or None). Status is PENDING, RUNNING, DONE, ERROR, CANCELED or PAUSED."""
    from qoolqit.execution import retrieve_remote_job

    job = retrieve_remote_job(connection(), job_id, batch_id=batch_id)
    status, results = job._query_job_progress()
    return status.name, results


def bitstring_counts(results) -> dict[float, dict[str, int]]:
    """{evaluation time (fraction of the sequence): {bitstring: count}} from a Results object."""
    out = {}
    for t in results.get_result_times("bitstrings"):
        out[round(float(t), 6)] = {str(k): int(v) for k, v in dict(results.get_result("bitstrings", t)).items()}
    return out
