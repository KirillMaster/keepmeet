import importlib
import json
import logging
import os
import subprocess
import sys
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

teams_using_mic = importlib.import_module("keepmeet.recorder").teams_using_mic
load_config = importlib.import_module("keepmeet.config").load_config
ship_waiting = importlib.import_module("keepmeet.remote").ship_waiting

API = "http://127.0.0.1:6070/api"
POLL = 5
SHIP_EVERY = 30
IDLE_STOP = int(os.getenv("KEEPMEET_IDLE_STOP", "300"))
BUSY = {"pending", "processing", "reformatting"}
CREATE_NO_WINDOW = 0x08000000
NEW_GROUP = 0x00000200

log_dir = ROOT / "data" / "logs"
log_dir.mkdir(parents=True, exist_ok=True)
logging.basicConfig(
    filename=log_dir / "autopilot.log",
    level=logging.INFO,
    format="%(asctime)s %(message)s",
)
log = logging.getLogger("autopilot")


def get(path: str):
    try:
        with urllib.request.urlopen(API + path, timeout=3) as r:
            return json.load(r)
    except Exception:
        return None


def server_pid() -> int | None:
    out = subprocess.run(["netstat", "-ano", "-p", "TCP"], capture_output=True, text=True,
                         creationflags=CREATE_NO_WINDOW).stdout
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[1].endswith(":6070") and parts[3] == "LISTENING":
            return int(parts[4])
    return None


def start():
    exe = ROOT / ".venv" / "Scripts" / "keepmeet.exe"
    out = open(log_dir / "keepmeet-app.log", "ab")
    subprocess.Popen(
        [str(exe), "app", "--no-browser"],
        cwd=ROOT, creationflags=CREATE_NO_WINDOW | NEW_GROUP,
        stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
    )
    log.info("keepmeet started (call or pending job)")


def stop():
    pid = server_pid()
    if pid:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                       creationflags=CREATE_NO_WINDOW)
        log.info("idle %ss after meeting -> keepmeet stopped (pid %s)", IDLE_STOP, pid)


def busy() -> bool:
    rec = get("/recorder/status") or {}
    if rec.get("recording") or rec.get("teams_in_call"):
        return True
    jobs = get("/jobs") or []
    return any(j.get("status") in BUSY for j in jobs)


def manual_session() -> bool:
    return (ROOT / "data" / ".meeting-skill").exists()


def pending_jobs() -> list[str]:
    out = []
    for f in sorted((ROOT / "data" / "jobs").glob("*.json")):
        try:
            if json.loads(f.read_text(encoding="utf-8")).get("status") == "pending":
                out.append(f.stem)
        except Exception:
            continue
    return out


@dataclass
class State:
    had_call: bool = False
    idle_since: float | None = None
    started_at: float = 0.0
    last_ship: float = float("-inf")


def _ship(state: State, now: float, deps, cfg) -> None:
    if now - state.last_ship >= SHIP_EVERY:
        state.last_ship = now
        shipped = deps.ship_waiting(cfg)
        if shipped:
            log.info("shipped to PC: %s", ", ".join(shipped))


def _maybe_start(state: State, now: float, deps, cfg, in_call: bool, up: bool) -> None:
    wanted = in_call or (cfg.processing_mode == "local" and deps.pending_jobs())
    if not wanted or up or now - state.started_at <= 60:
        return
    state.started_at = now
    deps.start()
    if not in_call:
        state.had_call = True


def step(state: State, now: float, deps, cfg) -> None:
    if cfg.processing_mode == "remote":
        _ship(state, now, deps, cfg)
    in_call = deps.in_call()
    up = deps.up()
    if in_call:
        state.had_call = True
        state.idle_since = None
    _maybe_start(state, now, deps, cfg, in_call, up)
    if not up:
        state.idle_since = None
    if in_call or not (up and state.had_call):
        return
    if deps.busy() or deps.manual_session():
        state.idle_since = None
    elif state.idle_since is None:
        state.idle_since = now
    elif now - state.idle_since >= IDLE_STOP:
        deps.stop()
        state.had_call = False
        state.idle_since = None


class RealDeps:
    in_call = staticmethod(teams_using_mic)
    start = staticmethod(start)
    stop = staticmethod(stop)
    busy = staticmethod(busy)
    pending_jobs = staticmethod(pending_jobs)
    manual_session = staticmethod(manual_session)
    ship_waiting = staticmethod(ship_waiting)

    @staticmethod
    def up() -> bool:
        return get("/recorder/status") is not None


def main():
    log.info("autopilot up (idle stop %ss)", IDLE_STOP)
    cfg = load_config()
    state = State()
    while True:
        try:
            step(state, time.time(), RealDeps, cfg)
        except Exception:
            log.exception("autopilot loop error")
        time.sleep(POLL)


if __name__ == "__main__":
    main()
