import json
import shutil
from pathlib import Path, PureWindowsPath

from .storage import JOBS_DIR, UPLOADS_DIR


class ImportError_(Exception):
    pass


def _basename(path: str) -> str:
    return PureWindowsPath(path).name


def _load_job(src: Path) -> dict:
    job_file = src / "job.json"
    if not job_file.is_file():
        raise ImportError_(f"job.json not found in {src}")
    try:
        data = json.loads(job_file.read_text(encoding="utf-8"))
        data["job_id"]
    except (json.JSONDecodeError, KeyError, TypeError) as e:
        raise ImportError_(f"invalid job.json in {src}: {e}")
    return data


def _referenced_names(data: dict) -> list[str]:
    paths = [data.get("audio_path"), *(data.get("tracks") or {}).values()]
    return [_basename(p) for p in paths if p]


def import_job_dir(src: Path) -> str:
    src = Path(src)
    data = _load_job(src)
    job_id = data["job_id"]

    job_file = JOBS_DIR / f"{job_id}.json"
    existing = json.loads(job_file.read_text(encoding="utf-8")) if job_file.exists() else None
    if existing is not None and existing.get("status") != "awaiting_pc":
        shutil.rmtree(src)
        return job_id

    missing = [n for n in _referenced_names(data) if not (src / n).is_file()]
    if missing:
        raise ImportError_(f"missing files in {src}: {', '.join(missing)}")

    dest = UPLOADS_DIR / job_id
    dest.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        if item.name != "job.json":
            shutil.move(str(item), str(dest / item.name))

    if data.get("audio_path"):
        data["audio_path"] = str(dest / _basename(data["audio_path"]))
    if data.get("tracks"):
        data["tracks"] = {k: str(dest / _basename(v)) for k, v in data["tracks"].items()}
    data.update(status="pending", stage=None, error=None, imported_from=data.get("device"))
    JOBS_DIR.mkdir(parents=True, exist_ok=True)
    job_file.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    shutil.rmtree(src)
    return job_id
