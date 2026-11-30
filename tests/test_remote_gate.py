import importlib
import sys
import threading
import types
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


def _stub_module(name: str):
    mod = types.ModuleType(name)
    mod.__path__ = []
    mod.__getattr__ = lambda attr: MagicMock(name=f"{name}.{attr}")
    sys.modules[name] = mod


def _import_server():
    for _ in range(30):
        try:
            return importlib.import_module("keepmeet.server.routes")
        except ModuleNotFoundError as e:
            if not e.name or e.name.startswith("keepmeet"):
                raise
            for k in [k for k in sys.modules if k.startswith("keepmeet.server")]:
                del sys.modules[k]
            _stub_module(e.name)
    raise RuntimeError("could not import keepmeet.server.routes")


_import_server()
from keepmeet.server import ingest, jobs, routes, storage  # noqa: E402


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.setenv("HF_TOKEN", "hf-test")
    monkeypatch.delenv("DEEPINFRA_API_KEY", raising=False)
    monkeypatch.chdir(tmp_path)
    data = tmp_path / "data"
    monkeypatch.setattr(storage, "DATA_DIR", data)
    monkeypatch.setattr(storage, "JOBS_DIR", data / "jobs")
    monkeypatch.setattr(storage, "UPLOADS_DIR", data / "uploads")
    monkeypatch.setattr(ingest, "UPLOADS_DIR", data / "uploads")
    monkeypatch.setattr(routes, "UPLOADS_DIR", data / "uploads", raising=False)
    return tmp_path


def _mode(tmp_path: Path, mode: str):
    (tmp_path / "config.yaml").write_text(f"processing:\n  mode: {mode}\n", encoding="utf-8")


def _recording(tmp_path: Path, name: str = "Standup-20261130_101500-rec.wav") -> Path:
    src = tmp_path / "rec" / name
    src.parent.mkdir(parents=True, exist_ok=True)
    src.write_bytes(b"RIFF fake wav")
    return src


class _RunSpy:
    def __init__(self):
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))


class _BlockingProcess:
    def __init__(self):
        self.calls = []
        self.release = threading.Event()

    def __call__(self, job_id, *args, **kwargs):
        self.calls.append(job_id)
        self.release.wait(5)


def _pending_job(tmp_path: Path, job_id: str, status: str = "pending", audio: bool = True) -> Path:
    audio_path = storage.UPLOADS_DIR / job_id / "a.wav"
    if audio:
        audio_path.parent.mkdir(parents=True, exist_ok=True)
        audio_path.write_bytes(b"RIFF")
    storage.create_job(job_id, {
        "job_id": job_id,
        "status": status,
        "stage": None,
        "title": "T",
        "meeting_date": "2026-11-30",
        "created_at": "2026-11-30T10:00:00",
        "audio_filename": "a.wav",
        "audio_path": str(audio_path),
        "source": "local-recorder",
    })
    return audio_path


# FR-002 / AS-3: remote mode -> awaiting_pc, nothing processed locally
def test_fr002_remote_mode_job_awaits_pc_and_is_not_run(env, monkeypatch):
    _mode(env, "remote")
    spy = _RunSpy()
    monkeypatch.setattr(ingest, "run_job", spy)
    monkeypatch.setattr(jobs, "run_job", spy)

    job_id = ingest.start_job_from_file(_recording(env), "Standup", "2026-11-30", "local-recorder")

    job = storage.read_job(job_id)
    assert job["status"] == "awaiting_pc"
    assert spy.calls == []
    assert Path(job["audio_path"]).exists()
    assert job["source"] == "local-recorder"


# FR-002: remote mode keeps tracks handling (signature unchanged)
def test_fr002_remote_mode_with_tracks_awaits_pc(env, monkeypatch):
    _mode(env, "remote")
    spy = _RunSpy()
    monkeypatch.setattr(ingest, "run_job", spy)
    mic = env / "rec" / "mic.wav"
    rec = _recording(env)
    mic.write_bytes(b"RIFF mic")

    job_id = ingest.start_job_from_file(rec, "Standup", "2026-11-30", "local-recorder", tracks={"mic": mic})

    job = storage.read_job(job_id)
    assert job["status"] == "awaiting_pc"
    assert Path(job["tracks"]["mic"]).exists()
    assert spy.calls == []


# FR-002 (local branch): local mode -> run_job called, behaviour unchanged
def test_fr002_local_mode_runs_job(env, monkeypatch):
    _mode(env, "local")
    from keepmeet.config import load_config
    assert load_config().processing_mode == "local"
    spy = _RunSpy()
    monkeypatch.setattr(ingest, "run_job", spy)

    job_id = ingest.start_job_from_file(_recording(env), "Standup", "2026-11-30", "local-recorder")

    job = storage.read_job(job_id)
    assert job["status"] == "pending"
    assert len(spy.calls) == 1
    args, _ = spy.calls[0]
    assert args[0] == job_id
    assert args[1] == job["audio_path"]
    assert args[2] == "2026-11-30"


# FR-002: after an app restart resume_interrupted_jobs leaves awaiting_pc / sent_to_pc alone
def test_fr002_resume_leaves_awaiting_and_sent_jobs_alone(env, monkeypatch):
    _mode(env, "remote")
    ingest_spy = _RunSpy()
    monkeypatch.setattr(ingest, "run_job", ingest_spy)
    job_id = ingest.start_job_from_file(_recording(env), "Standup", "2026-11-30", "local-recorder")
    assert storage.read_job(job_id)["status"] == "awaiting_pc"

    _pending_job(env, "sent-1", status="sent_to_pc")
    _pending_job(env, "sent-noaudio", status="sent_to_pc", audio=False)
    before = {j: storage.read_job(j) for j in (job_id, "sent-1", "sent-noaudio")}

    spy = _RunSpy()
    monkeypatch.setattr(jobs, "run_job", spy)
    jobs.resume_interrupted_jobs()

    assert spy.calls == []
    assert ingest_spy.calls == []
    for j, data in before.items():
        assert storage.read_job(j) == data
    assert storage.read_job(job_id)["status"] == "awaiting_pc"
    assert storage.read_job("sent-1")["status"] == "sent_to_pc"


# FR-005 / AS-6: start_pending twice -> True then False, run started once
def test_fr005_start_pending_twice_true_then_false(env, monkeypatch):
    fake = _BlockingProcess()
    monkeypatch.setattr(jobs, "_process", fake)
    _pending_job(env, "job-twice")
    try:
        assert jobs.start_pending("job-twice") is True
        assert "job-twice" in jobs._running
        assert jobs.start_pending("job-twice") is False
    finally:
        fake.release.set()
    for _ in range(100):
        if fake.calls:
            break
        threading.Event().wait(0.01)
    assert fake.calls == ["job-twice"]


# FR-005: running guard is a module-level set guarded by a threading.Lock
def test_fr005_running_guard_structures(env):
    assert isinstance(jobs._running, set)
    locks = [v for v in vars(jobs).values() if isinstance(v, type(threading.Lock()))]
    assert locks


# FR-005: run_job registers the id before starting the thread
def test_fr005_run_job_adds_id_to_running(env, monkeypatch):
    fake = _BlockingProcess()
    monkeypatch.setattr(jobs, "_process", fake)
    try:
        jobs.run_job("job-run", "x.wav", "2026-11-30")
        assert "job-run" in jobs._running
    finally:
        fake.release.set()
        jobs._running.discard("job-run")


# FR-005: _process removes the id in finally (even on failure)
def test_fr005_process_removes_id_in_finally(env, monkeypatch):
    def boom():
        raise RuntimeError("no config")

    monkeypatch.setattr(jobs, "load_config", boom)
    monkeypatch.setattr(jobs, "notify", lambda *a, **k: None)
    _pending_job(env, "job-fin")
    jobs._running.add("job-fin")
    jobs._process("job-fin", "x.wav", "2026-11-30")
    assert "job-fin" not in jobs._running
    assert storage.read_job("job-fin")["status"] == "failed"


# FR-005: start_pending rejects missing job, non-pending status, missing audio
@pytest.mark.parametrize("case", ["missing", "awaiting_pc", "processing", "completed", "no_audio"])
def test_fr005_start_pending_rejects(env, monkeypatch, case):
    fake = _BlockingProcess()
    fake.release.set()
    monkeypatch.setattr(jobs, "_process", fake)
    spy = _RunSpy()
    monkeypatch.setattr(jobs, "run_job", spy)
    job_id = f"job-reject-{case}"
    if case == "no_audio":
        _pending_job(env, job_id, audio=False)
    elif case != "missing":
        _pending_job(env, job_id, status=case)
    assert jobs.start_pending(job_id) is False
    assert spy.calls == []
    assert fake.calls == []


# FR-005: start_pending on a valid pending job calls run_job with its audio and date
def test_fr005_start_pending_calls_run_job(env, monkeypatch):
    spy = _RunSpy()
    monkeypatch.setattr(jobs, "run_job", spy)
    audio = _pending_job(env, "job-ok")
    assert jobs.start_pending("job-ok") is True
    assert len(spy.calls) == 1
    args, _ = spy.calls[0]
    assert args[:3] == ("job-ok", str(audio), "2026-11-30")


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(routes.router)
    return TestClient(app)


# FR-005 / AS-6: POST /api/jobs/{id}/process -> 200 {"ok": true}, then 409; unknown -> 404
def test_fr005_process_endpoint(env, monkeypatch, client):
    fake = _BlockingProcess()
    monkeypatch.setattr(jobs, "_process", fake)
    _pending_job(env, "job-http")
    try:
        r1 = client.post("/api/jobs/job-http/process")
        assert r1.status_code == 200
        assert r1.json() == {"ok": True}
        r2 = client.post("/api/jobs/job-http/process")
        assert r2.status_code == 409
    finally:
        fake.release.set()
    r3 = client.post("/api/jobs/does-not-exist/process")
    assert r3.status_code == 404
    for _ in range(100):
        if fake.calls:
            break
        threading.Event().wait(0.01)
    assert fake.calls == ["job-http"]


# FR-005: known job that is not pending -> 409
def test_fr005_process_endpoint_non_pending_409(env, monkeypatch, client):
    spy = _RunSpy()
    monkeypatch.setattr(jobs, "run_job", spy)
    _pending_job(env, "job-done", status="completed")
    r = client.post("/api/jobs/job-done/process")
    assert r.status_code == 409
    assert spy.calls == []
