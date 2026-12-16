"""Offline checks of the run worker against a scripted stand-in for Pasqal Cloud (no network, no emulator)."""

import time
from types import SimpleNamespace

import pytest

from celluloid_lab import cloud, runs
from celluloid_lab.runs import RunStore, Worker

N_JOBS = 3


# ------------------------------------------------------------------------------------------- stand-ins


class Clock:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


class FakeCompiled:
    duration_ns = 100


class FakeCfg:
    def __init__(self, size=1000):
        self.size = size

    def to_abstract_repr(self):
        return "x" * self.size


class FakeKind:
    @staticmethod
    def prepare(store, run):
        specs = [runs.job_spec("test", f"test job {n}", [[0, 0], [1, 0]], 1.0, 1.0, 1, [1.0], 100, init_bits="00")
                 for n in range(N_JOBS)]
        return specs, {}

    @staticmethod
    def analyze(store, run):
        return {"ok": True}


class FakeResponse:
    def __init__(self, code):
        self.status_code = code


class FakeHTTPError(Exception):
    def __init__(self, code):
        super().__init__(f"HTTP {code}")
        self.response = FakeResponse(code)


class SDKError(BaseException):
    """Like pasqal-cloud's errors (BatchFetchingError, ...), which derive from BaseException."""


def sdk_error(cause: BaseException) -> SDKError:
    try:
        try:
            raise cause
        except BaseException as c:
            raise SDKError("Batch fetching failed\nDetails: {...}") from c
    except SDKError as e:
        return e


def transient():
    return cloud.CloudRequestError("asking Pasqal Cloud", sdk_error(ConnectionError("connection reset")))


def permanent():
    return cloud.CloudRequestError("asking Pasqal Cloud", sdk_error(FakeHTTPError(404)))


class FakeCloud:
    """Scripted Pasqal Cloud: per-job submission failures, a list of poll failures, a job log like the real one."""

    def __init__(self):
        self.submitted = []
        self.submit_fail = {}  # job number -> exceptions raised by successive submissions
        self.late = set()  # job numbers whose submission completes after the caller stopped waiting (once)
        self.poll_fail = []  # exceptions raised by successive polls
        self.poll_error = None  # raised by every poll while set
        self.polls = 0
        self.cancelled = []
        self.cancel_error = None

    def submit(self, compiled, cfg, label, run_id=None, job_n=None):
        rec = dict(job_id=f"{run_id}/{job_n}/{len(self.submitted)}", batch_id="batch", run=run_id, job=job_n,
                   label=label, submitted="2026-12-16T00:00:00+00:00")
        if job_n in self.late:
            self.late.discard(job_n)
            cloud.log_submission(rec)  # the sending thread finished after the timeout
            self.submitted.append((run_id, job_n))
            raise cloud.CloudRequestError("submitting the job", TimeoutError("no answer within 240 s"))
        errs = self.submit_fail.get(job_n)
        if errs:
            raise errs.pop(0)
        cloud.log_submission(rec)
        self.submitted.append((run_id, job_n))
        return rec

    def poll(self, job_id, batch_id):
        self.polls += 1
        if self.poll_error is not None:
            raise self.poll_error
        if self.poll_fail:
            raise self.poll_fail.pop(0)
        return "DONE", "results"

    def cancel_job(self, job_id):
        if self.cancel_error is not None:
            raise self.cancel_error
        self.cancelled.append(job_id)


@pytest.fixture
def lab(tmp_path, monkeypatch):
    fake = FakeCloud()
    monkeypatch.setattr(cloud, "JOB_LOG", tmp_path / "cloud_jobs.jsonl")
    monkeypatch.setattr(cloud, "submit", fake.submit)
    monkeypatch.setattr(cloud, "poll", fake.poll)
    monkeypatch.setattr(cloud, "cancel_job", fake.cancel_job)
    monkeypatch.setattr(cloud, "reset_connection", lambda: None)
    monkeypatch.setattr(cloud, "bitstring_counts", lambda results: {1.0: {"00": 100}})
    sizes = {}
    monkeypatch.setattr(runs, "build_job", lambda store, run, spec: (FakeCompiled(), FakeCfg(sizes.get(spec["label"],
                                                                                                    1000))))
    store = RunStore(tmp_path / "runs")
    clock = Clock()
    worker = Worker(store, {"test": FakeKind}, clock=clock)
    run = store.create("test", {})
    return SimpleNamespace(fake=fake, store=store, clock=clock, worker=worker, run_id=run["id"], sizes=sizes)


def step(lab, seconds=0.0):
    lab.clock.t += seconds
    lab.worker.tick()
    return lab.store.load(lab.run_id)


def log_text(run):
    return "\n".join(m for _, m in run["log"])


# ------------------------------------------------------------------------------------------- error handling


def test_classify_sdk_errors():
    assert cloud.classify(sdk_error(FakeHTTPError(503))) == "transient"
    assert cloud.classify(sdk_error(FakeHTTPError(429))) == "transient"
    assert cloud.classify(sdk_error(FakeHTTPError(404))) == "permanent"
    assert cloud.classify(sdk_error(FakeHTTPError(401))) == "permanent"
    assert cloud.classify(sdk_error(ConnectionError("reset"))) == "transient"
    assert cloud.classify(TimeoutError("slow")) == "transient"
    assert cloud.classify(sdk_error(ValueError("odd"))) == "unknown"

    class LoginRequiredError(Exception):
        pass

    assert cloud.classify(LoginRequiredError("run pasqal-cloud auth login")) == "permanent"


def test_classify_real_pasqal_cloud_errors():
    requests = pytest.importorskip("requests")
    errors = pytest.importorskip("pasqal_cloud.errors")
    resp = requests.Response()
    resp.status_code, resp._content = 502, b""
    http = requests.HTTPError("502 Bad Gateway", response=resp)
    try:
        try:
            raise http
        except requests.HTTPError as e:
            raise errors.BatchFetchingError(e) from e
    except BaseException as exc:  # BatchFetchingError derives from BaseException
        assert not isinstance(exc, Exception)
        wrapped = cloud.CloudRequestError("polling", exc)
    assert isinstance(wrapped, Exception) and wrapped.kind == "transient" and wrapped.status_code == 502
    assert cloud.classify(requests.ConnectionError("reset")) == "transient"


def test_guarded_turns_base_exception_errors_into_ordinary_ones():
    def boom():
        raise sdk_error(FakeHTTPError(500))

    for timeout in (None, 5):
        with pytest.raises(cloud.CloudRequestError) as info:
            cloud.guarded("polling", boom, timeout=timeout)
        assert info.value.kind == "transient" and "SDKError: Batch fetching failed" in str(info.value)
        assert "Details" not in str(info.value)  # the JSON dump is dropped
    assert cloud.guarded("adding", lambda a, b: a + b, 2, 3, timeout=5) == 5
    with pytest.raises(KeyboardInterrupt):
        cloud.guarded("stopping", lambda: (_ for _ in ()).throw(KeyboardInterrupt()))


def test_guarded_stops_waiting_for_a_stalled_call():
    t0 = time.monotonic()
    with pytest.raises(cloud.CloudRequestError) as info:
        cloud.guarded("polling", time.sleep, 5, timeout=0.1)
    assert time.monotonic() - t0 < 2
    assert info.value.kind == "transient" and "no answer within" in str(info.value)


# ------------------------------------------------------------------------------------------- the worker


def test_run_goes_through_and_sends_each_job_once(lab):
    run = step(lab)
    run = step(lab, 10)
    assert run["status"] == "done" and run["results"] == {"ok": True}
    assert sorted(n for _, n in lab.fake.submitted) == list(range(N_JOBS))


def test_sdk_error_that_escapes_does_not_stop_the_worker(lab, monkeypatch):
    def raw_sdk_error(job_id, batch_id):
        raise sdk_error(FakeHTTPError(502))  # a BaseException, as pasqal-cloud raises it

    monkeypatch.setattr(cloud, "poll", raw_sdk_error)
    run = step(lab)  # must not raise
    assert run["status"] == "failed" and "SDKError" in run["error"]
    # the worker carries on with other runs
    monkeypatch.setattr(cloud, "poll", lab.fake.poll)
    lab.run_id = lab.store.create("test", {})["id"]
    step(lab)
    assert step(lab, 10)["status"] == "done"


def test_transient_status_errors_are_retried_with_backoff(lab):
    lab.fake.poll_fail = [transient() for _ in range(N_JOBS)]
    run = step(lab)
    assert run["status"] == "running" and run["stage"] == "wait"
    assert all(j["poll_errors"] == 1 for j in run["jobs"]) and "retrying in 12 s" in log_text(run)
    polls = lab.fake.polls
    run = step(lab, 5)  # inside the backoff: no request
    assert lab.fake.polls == polls and run["status"] == "running"
    run = step(lab, 10)
    assert run["status"] == "done"
    assert "answers again" in log_text(run) and not any("poll_errors" in j for j in run["jobs"])


def test_status_errors_fail_the_run_only_after_a_long_outage(lab):
    lab.fake.poll_error = transient()
    run = step(lab)
    while lab.clock.t - 1_000_000.0 < runs.POLL_GIVE_UP_SECONDS - 130:
        run = step(lab, 120)
        assert run["status"] == "running"
    for _ in range(3):
        run = step(lab, 120)
    assert run["status"] == "failed" and "no answer from Pasqal Cloud for 2" in run["error"]
    assert len(lab.fake.cancelled) == N_JOBS  # unfinished jobs are cancelled on the cloud


def test_refused_status_request_fails_at_once(lab):
    lab.fake.poll_fail = [permanent()]
    run = step(lab)
    assert run["status"] == "failed" and "refused the status request" in run["error"]


def test_failed_submission_keeps_earlier_job_ids_and_resends_nothing(lab):
    lab.fake.submit_fail = {1: [transient()]}
    run = step(lab)
    on_disk = lab.store.load(lab.run_id)
    assert on_disk["jobs"][0]["job_id"] and on_disk["jobs"][0]["status"] == "SUBMITTED"
    assert on_disk["jobs"][1]["status"] == "SUBMIT RETRY" and not on_disk["jobs"][1]["job_id"]
    assert run["status"] == "running" and run["stage"] == "submit"
    step(lab, 5)  # still inside the 15 s backoff
    assert len(lab.fake.submitted) == 1
    run = step(lab, 15)
    run = step(lab, 10)
    assert run["status"] == "done"
    assert sorted(n for _, n in lab.fake.submitted) == list(range(N_JOBS))  # each job sent once


def test_submission_gives_up_and_cancels_the_jobs_already_sent(lab):
    lab.fake.submit_fail = {1: [transient() for _ in range(runs.SUBMIT_ATTEMPTS)]}
    run = step(lab)
    for wait in runs.SUBMIT_BACKOFF:
        assert run["status"] == "running"
        run = step(lab, wait + 1)
    assert run["status"] == "failed" and f"after {runs.SUBMIT_ATTEMPTS} attempt(s)" in run["error"]
    assert lab.fake.cancelled == [run["jobs"][0]["job_id"]]


def test_refused_submission_fails_at_once(lab):
    lab.fake.submit_fail = {1: [permanent()]}
    run = step(lab)
    assert run["status"] == "failed" and "retrying cannot help" in run["error"]
    assert lab.fake.cancelled == [run["jobs"][0]["job_id"]]


def test_oversized_configuration_sends_nothing(lab):
    lab.sizes["test job 2"] = 200_000
    run = step(lab)
    assert run["status"] == "failed" and "Nothing was sent" in run["error"]
    assert lab.fake.submitted == []


def test_job_found_in_the_job_log_is_reattached_not_resent(lab):
    # job 1 reached Pasqal Cloud and the job log, but the server stopped before run.json was saved
    cloud.log_submission(dict(job_id="sent-before-restart", batch_id="batch", run=lab.run_id, job=1))
    run = step(lab)
    assert run["jobs"][1]["job_id"] == "sent-before-restart"
    assert sorted(n for _, n in lab.fake.submitted) == [0, 2]
    assert "re-attached" in log_text(run)


def test_submission_that_completes_after_the_timeout_is_reattached(lab):
    lab.fake.late = {1}
    run = step(lab)
    assert run["jobs"][1]["status"] == "SUBMIT RETRY"
    run = step(lab, 16)
    assert run["jobs"][1]["job_id"].startswith(f"{lab.run_id}/1/")
    assert sorted(n for _, n in lab.fake.submitted) == [0, 1, 2]  # job 1 was not sent a second time


def test_user_cancel_cancels_the_cloud_jobs(lab):
    lab.fake.poll_error = transient()
    step(lab)
    (lab.store.dir(lab.run_id) / "CANCEL").write_text("cancel")
    run = step(lab, 1)
    assert run["status"] == "cancelled" and len(lab.fake.cancelled) == N_JOBS


def test_cancelling_stops_at_the_first_unreachable_request(lab):
    lab.fake.poll_error = transient()
    lab.fake.cancel_error = transient()
    step(lab)
    (lab.store.dir(lab.run_id) / "CANCEL").write_text("cancel")
    run = step(lab, 1)
    assert run["status"] == "cancelled"
    assert "could not reach Pasqal Cloud to cancel job(s) 0, 1, 2" in log_text(run)
