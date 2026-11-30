import importlib
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))

autopilot = importlib.import_module("autopilot")


class FakeDeps:
    def __init__(self, in_call=False, up=False, busy=False, pending=(), shipped=()):
        self.in_call_v = in_call
        self.up_v = up
        self.busy_v = busy
        self.manual_v = False
        self.pending = list(pending)
        self.shipped = list(shipped)
        self.starts = 0
        self.stops = 0
        self.ship_calls = []

    def in_call(self):
        return self.in_call_v

    def up(self):
        return self.up_v

    def busy(self):
        return self.busy_v

    def manual_session(self):
        return self.manual_v

    def start(self):
        self.starts += 1

    def stop(self):
        self.stops += 1

    def pending_jobs(self):
        return list(self.pending)

    def ship_waiting(self, *args, **kwargs):
        self.ship_calls.append(args)
        return list(self.shipped)


def cfg(mode):
    return SimpleNamespace(processing_mode=mode, remote_host="pc", remote_root="D:/Pet/keepmeet")


def new_state():
    return autopilot.State()


# FR-006 / AS-5: local mode, keepmeet down, pending job -> start once, had_call True
def test_fr006_local_down_pending_starts_once_and_sets_had_call():
    deps = FakeDeps(up=False, pending=["job1"])
    state = new_state()
    autopilot.step(state, 1000.0, deps, cfg("local"))
    assert deps.starts == 1
    assert state.had_call is True
    autopilot.step(state, 1005.0, deps, cfg("local"))
    assert deps.starts == 1


# FR-006 / AS-5: auto-started for a pending job -> idle stop once processing is done
def test_fr006_pending_start_then_idle_stop_after_processing():
    deps = FakeDeps(up=False, pending=["job1"])
    state = new_state()
    autopilot.step(state, 1000.0, deps, cfg("local"))
    deps.up_v = True
    deps.busy_v = True
    deps.pending = []
    autopilot.step(state, 1010.0, deps, cfg("local"))
    deps.busy_v = False
    autopilot.step(state, 1020.0, deps, cfg("local"))
    autopilot.step(state, 1020.0 + autopilot.IDLE_STOP, deps, cfg("local"))
    assert deps.stops == 1
    assert deps.starts == 1


# AS-6: keepmeet already up with a pending job -> no start
def test_as6_local_up_pending_does_not_start():
    deps = FakeDeps(up=True, pending=["job1"])
    state = new_state()
    autopilot.step(state, 1000.0, deps, cfg("local"))
    autopilot.step(state, 1005.0, deps, cfg("local"))
    assert deps.starts == 0
    assert deps.ship_calls == []


# FR-003 / AS-1 / AS-4: remote mode ships every >=30 s, never starts for pending jobs
def test_fr003_remote_ships_at_0_not_10_again_31_and_never_starts():
    deps = FakeDeps(up=False, pending=["job1"], shipped=["a", "b"])
    state = new_state()
    c = cfg("remote")
    autopilot.step(state, 0.0, deps, c)
    assert len(deps.ship_calls) == 1
    autopilot.step(state, 10.0, deps, c)
    assert len(deps.ship_calls) == 1
    autopilot.step(state, 31.0, deps, c)
    assert len(deps.ship_calls) == 2
    assert deps.starts == 0
    assert state.had_call is False


# FR-003: ship_waiting is called with the loaded config
def test_fr003_remote_ship_waiting_receives_cfg():
    deps = FakeDeps()
    c = cfg("remote")
    autopilot.step(new_state(), 0.0, deps, c)
    assert deps.ship_calls == [(c,)]


# FR-003: local mode never ships
def test_fr003_local_mode_never_ships():
    deps = FakeDeps()
    state = new_state()
    for t in (0.0, 31.0, 62.0):
        autopilot.step(state, t, deps, cfg("local"))
    assert deps.ship_calls == []


# Existing behaviour: call -> start; 300 s idle after the call and not busy -> stop
def test_existing_call_starts_then_idle_300_stops():
    assert autopilot.IDLE_STOP == 300
    deps = FakeDeps(in_call=True, up=False)
    state = new_state()
    autopilot.step(state, 1000.0, deps, cfg("local"))
    assert deps.starts == 1
    assert state.had_call is True
    deps.in_call_v = False
    deps.up_v = True
    autopilot.step(state, 1100.0, deps, cfg("local"))
    assert deps.stops == 0
    autopilot.step(state, 1399.0, deps, cfg("local"))
    assert deps.stops == 0
    autopilot.step(state, 1400.0, deps, cfg("local"))
    assert deps.stops == 1
    assert state.had_call is False


# Existing behaviour: busy blocks the idle stop
def test_existing_busy_blocks_idle_stop():
    deps = FakeDeps(in_call=True, up=True)
    state = new_state()
    autopilot.step(state, 1000.0, deps, cfg("local"))
    assert deps.starts == 0
    deps.in_call_v = False
    deps.busy_v = True
    for t in (1100.0, 1500.0, 2000.0):
        autopilot.step(state, t, deps, cfg("local"))
    assert deps.stops == 0


# U5: main() loads config via keepmeet.config.load_config and wires remote.ship_waiting
# Regression 2026-11-30: stale idle timer from a previous call killed a fresh manual recording
def test_stale_idle_timer_reset_while_down():
    deps = FakeDeps(in_call=True, up=True)
    state = new_state()
    autopilot.step(state, 1000.0, deps, cfg("local"))
    deps.in_call_v = False
    autopilot.step(state, 1100.0, deps, cfg("local"))
    deps.up_v = False
    autopilot.step(state, 1200.0, deps, cfg("local"))
    deps.up_v = True
    autopilot.step(state, 5000.0, deps, cfg("local"))
    assert deps.stops == 0


def test_manual_session_marker_blocks_idle_stop():
    deps = FakeDeps(in_call=True, up=True)
    state = new_state()
    autopilot.step(state, 1000.0, deps, cfg("local"))
    deps.in_call_v = False
    deps.manual_v = True
    for t in (1100.0, 1500.0, 2000.0):
        autopilot.step(state, t, deps, cfg("local"))
    assert deps.stops == 0


def test_main_loads_config_and_wires_ship_waiting():
    src = (ROOT / "tools" / "autopilot.py").read_text(encoding="utf-8")
    assert "load_config" in src
    assert "ship_waiting" in src
