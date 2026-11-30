import json
import logging
import shutil
import socket
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from keepmeet.config import Config
from keepmeet.server import storage

logger = logging.getLogger(__name__)

TIMEOUT = 600


def _call(run, argv: list[str]) -> bool:
    kwargs: dict = {"timeout": TIMEOUT, "capture_output": True, "text": True}
    if sys.platform == "win32":
        kwargs["creationflags"] = subprocess.CREATE_NO_WINDOW
    try:
        result = run(argv, **kwargs)
    except Exception as exc:
        logger.warning("remote call failed: %s: %s", argv[0], exc)
        return False
    if result.returncode != 0:
        logger.warning("remote call rc=%s: %s %s", result.returncode, argv[0], getattr(result, "stderr", ""))
        return False
    return True


def reachable(cfg: Config, run=subprocess.run) -> bool:
    return _call(run, ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", cfg.remote_host, "echo ok"])


def _stage_outbox(job_id: str, job: dict) -> Path:
    outbox = storage.DATA_DIR / "outbox" / job_id
    if outbox.exists():
        shutil.rmtree(outbox)
    outbox.mkdir(parents=True)
    uploads = storage.UPLOADS_DIR / job_id
    if uploads.is_dir():
        for item in uploads.iterdir():
            if item.is_file():
                shutil.copy2(item, outbox / item.name)
    meta = {**job, "device": socket.gethostname()}
    (outbox / "job.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    return outbox


def _transfer(job_id: str, cfg: Config, outbox: Path, run) -> bool:
    host = cfg.remote_host
    remote = f"{cfg.remote_root}/data/incoming"
    partial = f"{remote}/{job_id}.partial"
    final = f"{remote}/{job_id}"
    steps = [
        ["ssh", host, f"mkdir -p '{partial}'"],
        ["scp", "-r", "-q", f"{outbox.as_posix()}/.", f"{host}:{partial}/"],
        [
            "ssh",
            host,
            f"cd '{cfg.remote_root}' && rm -rf '{final}' && mv '{partial}' '{final}' && '{cfg.remote_root}/.venv/Scripts/keepmeet.exe' import-job '{final}'",
        ],
    ]
    return all(_call(run, argv) for argv in steps)


def ship_job(job_id: str, cfg: Config, run=subprocess.run) -> bool:
    job = storage.read_job(job_id)
    if job is None:
        return False
    outbox = _stage_outbox(job_id, job)
    try:
        ok = _transfer(job_id, cfg, outbox, run)
    finally:
        shutil.rmtree(outbox, ignore_errors=True)
    if not ok:
        logger.warning("ship_job %s failed; stays awaiting_pc", job_id)
        return False
    storage.update_job(job_id, status="sent_to_pc", sent_at=datetime.now().isoformat(timespec="seconds"))
    return True


def ship_waiting(cfg: Config, run=subprocess.run) -> list[str]:
    if not reachable(cfg, run):
        return []
    waiting = [j for j in storage.list_jobs() if j["status"] == "awaiting_pc"]
    waiting.sort(key=lambda j: j["created_at"])
    shipped: list[str] = []
    for j in waiting:
        if not ship_job(j["job_id"], cfg, run):
            break
        shipped.append(j["job_id"])
    return shipped
