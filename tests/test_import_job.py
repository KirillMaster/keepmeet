"""Acceptance tests for U3: PC import-job command (FR-004, FR-007, AS-2, AS-6)."""
import importlib
import json
from pathlib import Path
from unittest import mock

import pytest
import requests
from click.testing import CliRunner

from keepmeet.server import storage

JOB_ID = "20261130-101500-abcd"
LAPTOP_DIR = f"C:/pet/keepmeet/data/uploads/{JOB_ID}"


def _importer():
    return importlib.import_module("keepmeet.server.importer")


@pytest.fixture
def tmp_storage(tmp_path, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setattr(storage, "DATA_DIR", data)
    monkeypatch.setattr(storage, "JOBS_DIR", data / "jobs")
    monkeypatch.setattr(storage, "UPLOADS_DIR", data / "uploads")
    try:
        imp = _importer()
    except ImportError:
        imp = None
    if imp is not None:
        for name in ("DATA_DIR", "JOBS_DIR", "UPLOADS_DIR"):
            monkeypatch.setattr(imp, name, getattr(storage, name), raising=False)
    return data


def _job_record(status="awaiting_pc"):
    return {
        "job_id": JOB_ID,
        "status": status,
        "stage": "waiting",
        "error": "pc offline",
        "title": "Weekly sync",
        "meeting_date": "2026-11-30",
        "language": "en",
        "created_at": "2026-11-30T10:15:00",
        "source": "teams",
        "audio_path": f"{LAPTOP_DIR}/mix.m4a",
        "tracks": {
            "system": f"{LAPTOP_DIR}/system.wav",
            "mic": f"{LAPTOP_DIR}/mic.wav",
        },
        "device": "LAPTOP-KIRILL",
    }


def _make_src(tmp_path, record=None, with_job_json=True,
              files=("mix.m4a", "system.wav", "mic.wav")):
    src = tmp_path / "incoming" / JOB_ID
    src.mkdir(parents=True)
    for name in files:
        (src / name).write_bytes(f"content-{name}".encode())
    if with_job_json:
        (src / "job.json").write_text(json.dumps(record or _job_record()), encoding="utf-8")
    return src


def _same(p, expected: Path) -> bool:
    return Path(p).resolve() == expected.resolve()


# FR-004, AS-2, FR-007
def test_fr004_import_rewrites_paths_sets_pending_keeps_tracks_and_removes_src(tmp_path, tmp_storage):
    src = _make_src(tmp_path)
    job_id = _importer().import_job_dir(src)
    assert job_id == JOB_ID

    up = storage.UPLOADS_DIR / JOB_ID
    for name in ("mix.m4a", "system.wav", "mic.wav"):
        assert (up / name).read_bytes() == f"content-{name}".encode()
    assert not (up / "job.json").exists()

    job = json.loads((storage.JOBS_DIR / f"{JOB_ID}.json").read_text(encoding="utf-8"))
    assert job["job_id"] == JOB_ID
    assert job["status"] == "pending"
    assert job["stage"] is None
    assert job["error"] is None
    assert job["imported_from"] == "LAPTOP-KIRILL"
    assert _same(job["audio_path"], up / "mix.m4a")
    assert set(job["tracks"].keys()) == {"system", "mic"}
    assert _same(job["tracks"]["system"], up / "system.wav")
    assert _same(job["tracks"]["mic"], up / "mic.wav")
    assert "C:/pet" not in json.dumps(job)
    assert job["title"] == "Weekly sync"
    assert not src.exists()


# FR-004: overwrite existing files in UPLOADS_DIR/<id>/
def test_fr004_import_overwrites_existing_upload_files(tmp_path, tmp_storage):
    up = storage.UPLOADS_DIR / JOB_ID
    up.mkdir(parents=True)
    (up / "mix.m4a").write_bytes(b"old")
    src = _make_src(tmp_path)
    _importer().import_job_dir(src)
    assert (up / "mix.m4a").read_bytes() == b"content-mix.m4a"


# FR-004 / EC-1: existing awaiting_pc record is re-imported
def test_ec1_existing_awaiting_pc_is_reimported(tmp_path, tmp_storage):
    storage.create_job(JOB_ID, _job_record(status="awaiting_pc"))
    src = _make_src(tmp_path)
    assert _importer().import_job_dir(src) == JOB_ID
    job = storage.read_job(JOB_ID)
    assert job["status"] == "pending"
    assert _same(job["audio_path"], storage.UPLOADS_DIR / JOB_ID / "mix.m4a")
    assert not src.exists()


# EC-1 idempotency: re-import when the job already exists as pending
def test_ec1_reimport_existing_pending_is_noop_success(tmp_path, tmp_storage):
    existing = dict(_job_record(status="pending"))
    existing["audio_path"] = "D:/pc/data/uploads/x/mix.m4a"
    existing["marker"] = "keep-me"
    storage.create_job(JOB_ID, existing)
    before = (storage.JOBS_DIR / f"{JOB_ID}.json").read_text(encoding="utf-8")

    src = _make_src(tmp_path)
    assert _importer().import_job_dir(src) == JOB_ID

    after = (storage.JOBS_DIR / f"{JOB_ID}.json").read_text(encoding="utf-8")
    assert after == before
    assert not src.exists()
    assert not (storage.UPLOADS_DIR / JOB_ID / "mix.m4a").exists()


# FR-004 error path: missing job.json -> error, no job created
def test_fr004_missing_job_json_raises_and_creates_no_job(tmp_path, tmp_storage):
    imp = _importer()
    src = _make_src(tmp_path, with_job_json=False)
    with pytest.raises(Exception):
        imp.import_job_dir(src)
    assert not (storage.JOBS_DIR / f"{JOB_ID}.json").exists()
    if storage.JOBS_DIR.exists():
        assert list(storage.JOBS_DIR.glob("*.json")) == []


# FR-007: a referenced file that is absent -> error, no job created
def test_fr007_missing_referenced_file_raises_and_creates_no_job(tmp_path, tmp_storage):
    imp = _importer()
    src = _make_src(tmp_path, files=("mix.m4a", "system.wav"))
    with pytest.raises(Exception):
        imp.import_job_dir(src)
    assert not (storage.JOBS_DIR / f"{JOB_ID}.json").exists()


def _cli():
    from keepmeet.cli import cli
    return cli


# AS-6: CLI posts /process once and reports started on 200
def test_as6_cli_import_job_posts_process_and_reports_started(tmp_path, tmp_storage):
    src = _make_src(tmp_path)
    with mock.patch("requests.post", return_value=mock.Mock(status_code=200)) as post:
        result = CliRunner().invoke(_cli(), ["import-job", str(src)])
    assert result.exit_code == 0, result.output
    post.assert_called_once()
    args, kwargs = post.call_args
    url = args[0] if args else kwargs.get("url")
    assert url == f"http://127.0.0.1:6070/api/jobs/{JOB_ID}/process"
    assert kwargs.get("timeout") == 5
    assert f"imported {JOB_ID} started" in result.output
    assert storage.read_job(JOB_ID)["status"] == "pending"


# AS-6: non-200 -> imported without 'started'
def test_as6_cli_import_job_non_200_prints_imported_only(tmp_path, tmp_storage):
    src = _make_src(tmp_path)
    with mock.patch("requests.post", return_value=mock.Mock(status_code=409)):
        result = CliRunner().invoke(_cli(), ["import-job", str(src)])
    assert result.exit_code == 0, result.output
    assert f"imported {JOB_ID}" in result.output
    assert "started" not in result.output


# FR-004: server down (ConnectionError) is not an error
def test_fr004_cli_import_job_server_down_still_exit_0(tmp_path, tmp_storage):
    src = _make_src(tmp_path)
    with mock.patch("requests.post", side_effect=requests.ConnectionError("refused")) as post:
        result = CliRunner().invoke(_cli(), ["import-job", str(src)])
    assert result.exit_code == 0, result.output
    post.assert_called_once()
    assert f"imported {JOB_ID}" in result.output
    assert "started" not in result.output
    assert storage.read_job(JOB_ID)["status"] == "pending"


# FR-004: failed import -> non-zero exit code
def test_fr004_cli_import_job_failure_exits_nonzero(tmp_path, tmp_storage):
    src = _make_src(tmp_path, with_job_json=False)
    with mock.patch("requests.post") as post:
        result = CliRunner().invoke(_cli(), ["import-job", str(src)])
    assert result.exit_code != 0
    assert "No such command" not in result.output
    post.assert_not_called()
    assert not (storage.JOBS_DIR / f"{JOB_ID}.json").exists()
