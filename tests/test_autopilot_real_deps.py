import importlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

autopilot = importlib.import_module("autopilot")


def test_pending_jobs_lists_only_pending(tmp_path, monkeypatch):
    jobs = tmp_path / "data" / "jobs"
    jobs.mkdir(parents=True)
    (jobs / "a.json").write_text(json.dumps({"status": "pending"}), encoding="utf-8")
    (jobs / "b.json").write_text(json.dumps({"status": "done"}), encoding="utf-8")
    (jobs / "c.json").write_text("{broken", encoding="utf-8")
    monkeypatch.setattr(autopilot, "ROOT", tmp_path)
    assert autopilot.pending_jobs() == ["a"]


def test_pending_jobs_missing_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(autopilot, "ROOT", tmp_path)
    assert autopilot.pending_jobs() == []


def test_real_deps_up(monkeypatch):
    monkeypatch.setattr(autopilot, "get", lambda path: None)
    assert autopilot.RealDeps.up() is False
    monkeypatch.setattr(autopilot, "get", lambda path: {})
    assert autopilot.RealDeps.up() is True


def test_ship_logs_shipped_ids():
    state = autopilot.State()
    deps = SimpleNamespace(ship_waiting=lambda cfg: ["x", "y"])
    autopilot._ship(state, 5.0, deps, None)
    assert state.last_ship == 5.0


def test_main_runs_step_with_loaded_config(monkeypatch):
    cfg = SimpleNamespace(processing_mode="local")
    calls = []
    monkeypatch.setattr(autopilot, "load_config", lambda: cfg)
    monkeypatch.setattr(autopilot, "step", lambda state, now, deps, c: calls.append((deps, c)))

    def stop_loop(_):
        raise KeyboardInterrupt

    monkeypatch.setattr(autopilot.time, "sleep", stop_loop)
    with pytest.raises(KeyboardInterrupt):
        autopilot.main()
    assert calls == [(autopilot.RealDeps, cfg)]


def test_main_survives_step_error(monkeypatch):
    monkeypatch.setattr(autopilot, "load_config", lambda: SimpleNamespace(processing_mode="local"))

    def boom(*a):
        raise RuntimeError("x")

    monkeypatch.setattr(autopilot, "step", boom)

    def stop_loop(_):
        raise KeyboardInterrupt

    monkeypatch.setattr(autopilot.time, "sleep", stop_loop)
    with pytest.raises(KeyboardInterrupt):
        autopilot.main()
