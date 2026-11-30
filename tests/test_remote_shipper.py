import importlib
import json
import socket
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

from keepmeet.config import Config
from keepmeet.server import storage

HOST = "pc"
ROOT = "D:/Pet/keepmeet"
REMOTE = f"{ROOT}/data/incoming"


def _cfg() -> Config:
    return Config(
        hf_token="hf",
        deepinfra_api_key="",
        confluence_base_url="",
        confluence_email="",
        confluence_api_token="",
        confluence_space_key="",
        confluence_parent_page_id=None,
        speaker_profiles_dir="./speaker_profiles",
        default_speaker_profile="default.json",
        graph_client_id="",
        graph_tenant_id="",
        teams_enabled=False,
        teams_poll_interval=300,
        teams_recordings_folder="Recordings",
        processing_mode="remote",
        remote_host=HOST,
        remote_root=ROOT,
    )


@pytest.fixture
def env(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    data = tmp_path / "data"
    monkeypatch.setattr(storage, "DATA_DIR", data)
    monkeypatch.setattr(storage, "JOBS_DIR", data / "jobs")
    monkeypatch.setattr(storage, "UPLOADS_DIR", data / "uploads")
    return tmp_path


class _LazyRemote:
    def __getattr__(self, name):
        return getattr(importlib.import_module("keepmeet.remote"), name)


@pytest.fixture
def remote(env):
    return _LazyRemote()


def _job(job_id: str, status: str = "awaiting_pc", created_at: str = "2026-11-30T10:00:00") -> dict:
    up = storage.UPLOADS_DIR / job_id
    up.mkdir(parents=True, exist_ok=True)
    (up / "x.m4a").write_bytes(b"mix")
    (up / "system.wav").write_bytes(b"sys")
    data = {
        "job_id": job_id,
        "status": status,
        "title": f"Meeting {job_id}",
        "meeting_date": "2026-11-30",
        "language": "ru",
        "created_at": created_at,
        "source": "local",
        "audio_path": str(up / "x.m4a"),
        "tracks": {"system": str(up / "system.wav")},
    }
    storage.create_job(job_id, data)
    return data


class FakeRun:
    def __init__(self, fail_on=None, reach_rc=0, reach_exc=None):
        self.calls = []
        self.kwargs = []
        self.fail_on = fail_on
        self.reach_rc = reach_rc
        self.reach_exc = reach_exc
        self.snapshots = {}

    def __call__(self, argv, *args, **kwargs):
        argv = list(argv)
        self.calls.append(argv)
        self.kwargs.append(kwargs)
        kind = _kind(argv)
        if kind == "echo":
            if self.reach_exc is not None:
                raise self.reach_exc
            return subprocess.CompletedProcess(argv, self.reach_rc, "ok\n", "")
        if kind == "scp":
            src = Path(argv[-2].rstrip("/\\.").rstrip("/\\"))
            self.snapshots[argv[-1]] = (
                {p.name: p.read_bytes() for p in src.iterdir()} if src.is_dir() else None
            )
        rc = 1 if self.fail_on and self.fail_on(kind, argv) else 0
        return subprocess.CompletedProcess(argv, rc, "", "boom" if rc else "")

    def kinds(self):
        return [_kind(a) for a in self.calls]


def _kind(argv):
    if argv[0] == "scp":
        return "scp"
    last = argv[-1]
    if last == "echo ok":
        return "echo"
    if last.startswith("mkdir -p"):
        return "mkdir"
    if last.startswith(("mv ", "rm -rf ", "cd ")):
        return "mv"
    return "other"


def _mv_cmd(job_id):
    return (
        f"cd '{ROOT}' && rm -rf '{REMOTE}/{job_id}' && mv '{REMOTE}/{job_id}.partial' '{REMOTE}/{job_id}' && "
        f"'{ROOT}/.venv/Scripts/keepmeet.exe' import-job '{REMOTE}/{job_id}'"
    )


# FR-003: reachable() uses exact ssh probe argv, timeout 600, CREATE_NO_WINDOW on Windows
def test_reachable_exact_probe_argv_and_flags(remote):
    run = FakeRun()
    assert remote.reachable(_cfg(), run) is True
    assert run.calls == [["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", HOST, "echo ok"]]
    assert run.kwargs[0].get("timeout") == 600
    if sys.platform == "win32":
        assert run.kwargs[0].get("creationflags") == subprocess.CREATE_NO_WINDOW


# FR-003: rc != 0 -> unreachable
def test_reachable_nonzero_rc_is_false(remote):
    assert remote.reachable(_cfg(), FakeRun(reach_rc=255)) is False


# FR-003: exception (timeout) -> unreachable
def test_reachable_timeout_is_false(remote):
    run = FakeRun(reach_exc=subprocess.TimeoutExpired(["ssh"], 600))
    assert remote.reachable(_cfg(), run) is False


# AS-3: PC unreachable -> no mkdir/scp, job stays awaiting_pc, nothing shipped
def test_unreachable_ships_nothing(remote):
    _job("j1")
    run = FakeRun(reach_rc=255)
    assert remote.ship_waiting(_cfg(), run=run) == []
    assert run.kinds() == ["echo"]
    assert storage.read_job("j1")["status"] == "awaiting_pc"
    assert "sent_at" not in storage.read_job("j1")


# AS-1 / FR-003 / FR-007: success path — echo, mkdir .partial, scp, mv+import-job in order
def test_success_calls_in_order_and_marks_sent(remote):
    _job("j1")
    run = FakeRun()
    before = datetime.now()
    assert remote.ship_waiting(_cfg(), run=run) == ["j1"]

    assert run.kinds() == ["echo", "mkdir", "scp", "mv"]
    mkdir, scp, mv = run.calls[1], run.calls[2], run.calls[3]

    assert mkdir[0] == "ssh" and HOST in mkdir
    assert mkdir[-1] == f"mkdir -p '{REMOTE}/j1.partial'"

    assert scp[0] == "scp" and "-r" in scp and "-q" in scp
    assert scp[-1] == f"{HOST}:{REMOTE}/j1.partial/"
    assert scp[-2].replace("\\", "/").endswith("outbox/j1/.")

    assert mv[0] == "ssh" and HOST in mv
    assert mv[-1] == _mv_cmd("j1")

    for kw in run.kwargs:
        assert kw.get("timeout") == 600
        if sys.platform == "win32":
            assert kw.get("creationflags") == subprocess.CREATE_NO_WINDOW

    job = storage.read_job("j1")
    assert job["status"] == "sent_to_pc"
    sent = datetime.fromisoformat(job["sent_at"])
    assert sent.replace(tzinfo=None) >= before.replace(microsecond=0)

    assert not (storage.DATA_DIR / "outbox" / "j1").exists()


# FR-003 / FR-007: outbox staged = uploads/<id>/* + job.json (record + device) at scp time
def test_outbox_contents_at_scp_time(remote):
    rec = _job("j1")
    run = FakeRun()
    assert remote.ship_job("j1", _cfg(), run) is True
    snap = run.snapshots[f"{HOST}:{REMOTE}/j1.partial/"]
    assert snap is not None
    assert set(snap) == {"x.m4a", "system.wav", "job.json"}
    assert snap["x.m4a"] == b"mix"
    assert snap["system.wav"] == b"sys"
    meta = json.loads(snap["job.json"].decode("utf-8"))
    assert meta["device"] == socket.gethostname()
    assert meta["job_id"] == "j1"
    assert meta["audio_path"] == rec["audio_path"]
    assert meta["tracks"] == rec["tracks"]
    assert meta["title"] == "Meeting j1"
    assert not (storage.DATA_DIR / "outbox" / "j1").exists()


# FR-007 / AS-3: scp fails -> no import-job, stays awaiting_pc, no local half-state, False
def test_scp_failure_keeps_awaiting_and_skips_import(remote):
    _job("j1")
    run = FakeRun(fail_on=lambda kind, argv: kind == "scp")
    assert remote.ship_job("j1", _cfg(), run) is False
    assert "mv" not in run.kinds()
    assert not any("import-job" in " ".join(a) for a in run.calls)
    job = storage.read_job("j1")
    assert job["status"] == "awaiting_pc"
    assert "sent_at" not in job
    assert not (storage.DATA_DIR / "outbox" / "j1").exists()
    assert (storage.UPLOADS_DIR / "j1" / "x.m4a").read_bytes() == b"mix"


# FR-003: scp failure inside ship_waiting -> [] and status unchanged
def test_ship_waiting_scp_failure_returns_empty(remote):
    _job("j1")
    run = FakeRun(fail_on=lambda kind, argv: kind == "scp")
    assert remote.ship_waiting(_cfg(), run=run) == []
    assert storage.read_job("j1")["status"] == "awaiting_pc"


# FR-007: mv+import failure -> False, stays awaiting_pc
def test_import_failure_keeps_awaiting(remote):
    _job("j1")
    run = FakeRun(fail_on=lambda kind, argv: kind == "mv")
    assert remote.ship_job("j1", _cfg(), run) is False
    assert storage.read_job("j1")["status"] == "awaiting_pc"
    assert not (storage.DATA_DIR / "outbox" / "j1").exists()


# AS-4 / FR-003: two waiting jobs shipped oldest first by created_at
def test_two_waiting_jobs_oldest_first(remote):
    _job("newer", created_at="2026-11-30T12:00:00")
    _job("older", created_at="2026-11-30T09:00:00")
    run = FakeRun()
    assert remote.ship_waiting(_cfg(), run=run) == ["older", "newer"]
    mkdirs = [a[-1] for a in run.calls if _kind(a) == "mkdir"]
    assert mkdirs == [
        f"mkdir -p '{REMOTE}/older.partial'",
        f"mkdir -p '{REMOTE}/newer.partial'",
    ]
    assert run.kinds() == ["echo", "mkdir", "scp", "mv", "mkdir", "scp", "mv"]
    assert storage.read_job("older")["status"] == "sent_to_pc"
    assert storage.read_job("newer")["status"] == "sent_to_pc"


# FR-003: stop at the first failure
def test_stops_at_first_failure(remote):
    _job("older", created_at="2026-11-30T09:00:00")
    _job("newer", created_at="2026-11-30T12:00:00")
    run = FakeRun(fail_on=lambda kind, argv: kind == "scp")
    assert remote.ship_waiting(_cfg(), run=run) == []
    assert run.kinds() == ["echo", "mkdir", "scp"]
    assert storage.read_job("older")["status"] == "awaiting_pc"
    assert storage.read_job("newer")["status"] == "awaiting_pc"


# FR-003: pending/done/sent_to_pc jobs are ignored
def test_non_waiting_statuses_ignored(remote):
    _job("p", status="pending", created_at="2026-11-30T08:00:00")
    _job("d", status="done", created_at="2026-11-30T08:10:00")
    _job("s", status="sent_to_pc", created_at="2026-11-30T08:20:00")
    _job("w", status="awaiting_pc", created_at="2026-11-30T08:30:00")
    run = FakeRun()
    assert remote.ship_waiting(_cfg(), run=run) == ["w"]
    shipped = [a[-1] for a in run.calls if _kind(a) == "mv"]
    assert shipped == [_mv_cmd("w")]
    assert storage.read_job("p")["status"] == "pending"
    assert storage.read_job("d")["status"] == "done"
    assert storage.read_job("s")["status"] == "sent_to_pc"


# FR-003: retry after failure succeeds and overwrites .partial (mkdir -p again, same target)
def test_retry_after_failure_succeeds(remote):
    _job("j1")
    bad = FakeRun(fail_on=lambda kind, argv: kind == "scp")
    assert remote.ship_waiting(_cfg(), run=bad) == []
    good = FakeRun()
    assert remote.ship_waiting(_cfg(), run=good) == ["j1"]
    assert good.calls[1][-1] == f"mkdir -p '{REMOTE}/j1.partial'"
    assert storage.read_job("j1")["status"] == "sent_to_pc"
