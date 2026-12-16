"""HTTP server: the browser front end plus a small JSON API. Binds to 127.0.0.1 only.

    python -m celluloid_lab            (http://127.0.0.1:8765)
"""

from __future__ import annotations

import math
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import __version__, cloud, network, physics, storage
from .runs import POLL_GIVE_UP_SECONDS, RunStore, Worker

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"

store = RunStore(cloud.RUNS_DIR)
KINDS = {"store": storage.Store, "retrieve": storage.Retrieve, "network": network.Network, "probe": network.Probe}
worker = Worker(store, KINDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not worker.is_alive():
        worker.start()
    yield
    worker.stop_event.set()
    worker.wake.set()


app = FastAPI(title="Ce[]uloid lab", version=__version__, lifespan=lifespan)


@app.middleware("http")
async def no_stale_front_end(request, call_next):
    """Revalidate the page and its scripts on every load, so testers always get the current front end."""
    response = await call_next(request)
    if request.url.path == "/" or request.url.path.startswith("/static"):
        response.headers["Cache-Control"] = "no-cache"
    return response


def _bad(exc: Exception):
    raise HTTPException(status_code=400, detail=str(exc))


def _load(run_id: str) -> dict:
    try:
        return store.load(run_id)
    except (KeyError, FileNotFoundError):
        raise HTTPException(status_code=404, detail=f"no run {run_id!r}") from None


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


app.mount("/static", StaticFiles(directory=WEB), name="static")


@app.get("/api/config")
def config():
    return dict(
        version=__version__,
        rules=[r.as_dict() for r in physics.RULES.values()],
        omega_range=physics.OMEGA_RANGE, delta_range=physics.DELTA_RANGE, max_steps=physics.MAX_STEPS,
        cloud_state_max_atoms=physics.CLOUD_STATE_MAX_ATOMS, local_exact_max_atoms=physics.LOCAL_EXACT_MAX_ATOMS,
        max_atoms=physics.MAX_ATOMS, max_blocks=storage.MAX_BLOCKS, layouts=network.LAYOUTS,
        credentials_missing=cloud.missing_credentials(), runs_dir=str(cloud.RUNS_DIR),
        poll_give_up_minutes=round(POLL_GIVE_UP_SECONDS / 60),
    )


@app.post("/api/connection")
def check_connection():
    try:
        return cloud.check_connection()
    except Exception as exc:
        return JSONResponse(status_code=502, content=dict(ok=False, detail=f"{exc.__class__.__name__}: {exc}"))


@app.get("/api/preview")
def preview(register: str, rule: str = "edge", omega: float | None = None, delta: float | None = None,
            steps: int = 4):
    """Register drawing and hardware feasibility before anything is sent."""
    try:
        reg = physics.make_register(register)
        r = physics.resolve_rule(rule, omega, delta)
    except ValueError as exc:
        _bad(exc)
    t_ns = steps * math.pi / r.omega / physics.ANALOG_ENERGY_UNIT * 1e3
    return dict(register=reg.as_dict(), rule=r.as_dict(), steps=steps, emulated_duration_ns=t_ns,
                hardware=physics.hardware_note(r.omega, r.delta, steps, reg),
                exact_retrieval=reg.N <= physics.CLOUD_STATE_MAX_ATOMS)


@app.post("/api/tokenize")
def tokenize(body: dict = Body(...)):
    tokens = network.tokenize(str(body.get("text", "")))
    return dict(tokens=tokens, seeds=network.default_seeds(tokens))


def _new_run(kind: str, params: dict, parent: str | None = None, title: str = ""):
    run = store.create(kind, params, parent=parent, title=title)
    worker.wake.set()
    return run


@app.post("/api/store")
def create_store(body: dict = Body(...)):
    try:
        params = storage.validate_store(body)
    except ValueError as exc:
        _bad(exc)
    _require_credentials()
    title = (repr(params["data"]) if params["data_kind"] == "text" else f"{len(params['bits'])} bits") + \
        f" · {params['register']} · {params['key']['rule']['name']} x{params['key']['steps']}"
    return _new_run("store", params, title=title)


@app.post("/api/retrieve")
def create_retrieve(body: dict = Body(...)):
    parent = _load(str(body.get("store_id", "")))
    try:
        params = storage.validate_retrieve(body, parent)
    except ValueError as exc:
        _bad(exc)
    _require_credentials()
    k = params["key"]
    title = f"{params['method']} · key {k['rule']['name']} x{k['steps']}" + \
        (f" · damage {params['damage']}" if params["damage"] else "") + \
        (f" · drift {params['drift']:g}" if params["drift"] else "")
    return _new_run("retrieve", params, parent=parent["id"], title=title)


@app.post("/api/network")
def create_network(body: dict = Body(...)):
    try:
        params = network.validate_network(body)
    except ValueError as exc:
        _bad(exc)
    _require_credentials()
    title = f"{' '.join(params['tokens'])[:40]} · {params['layout']} · {params['rule']['name']} x{params['steps']}"
    return _new_run("network", params, title=title)


@app.post("/api/probe")
def create_probe(body: dict = Body(...)):
    parent = _load(str(body.get("network_id", "")))
    if parent["status"] != "done":
        _bad(ValueError("wait until the network run is done before probing it"))
    try:
        params = network.validate_probe(body, parent)
    except ValueError as exc:
        _bad(exc)
    _require_credentials()
    tok = parent["params"]["tokens"][params["token"]]
    return _new_run("probe", params, parent=parent["id"], title=f"probe {tok!r}")


def _require_credentials():
    miss = cloud.missing_credentials()
    if miss:
        _bad(RuntimeError(f"Pasqal Cloud credentials missing ({', '.join(miss)}): add them to .env and restart"))


@app.get("/api/runs")
def list_runs():
    return store.list()


@app.get("/api/runs/{run_id}")
def get_run(run_id: str):
    return _load(run_id)


@app.post("/api/runs/{run_id}/cancel")
def cancel_run(run_id: str):
    run = _load(run_id)
    if run["status"] not in ("queued", "running"):
        _bad(ValueError(f"run is {run['status']}"))
    (store.dir(run_id) / "CANCEL").write_text("cancel", encoding="utf-8")
    worker.wake.set()
    return dict(ok=True)


def main():
    import uvicorn

    host = os.environ.get("CELLULOID_LAB_HOST", "127.0.0.1")
    port = int(os.environ.get("CELLULOID_LAB_PORT", "8765"))
    print(f"Ce[]uloid lab on http://{host}:{port}  (runs in {cloud.RUNS_DIR})")
    uvicorn.run(app, host=host, port=port, log_level="warning")
