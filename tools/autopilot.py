import json
import logging
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from keepmeet.recorder import teams_using_mic  # noqa: E402

API = "http://127.0.0.1:6070/api"
POLL = 5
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
    log.info("call detected -> keepmeet started")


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


def main():
    log.info("autopilot up (idle stop %ss)", IDLE_STOP)
    had_call = False
    idle_since = None
    started_at = 0.0
    while True:
        try:
            in_call = teams_using_mic()
            up = get("/recorder/status") is not None
            if in_call:
                had_call = True
                idle_since = None
                if not up and time.time() - started_at > 60:
                    started_at = time.time()
                    start()
            elif up and had_call:
                if busy():
                    idle_since = None
                elif idle_since is None:
                    idle_since = time.time()
                elif time.time() - idle_since >= IDLE_STOP:
                    stop()
                    had_call = False
                    idle_since = None
        except Exception:
            log.exception("autopilot loop error")
        time.sleep(POLL)


if __name__ == "__main__":
    main()
