from keepmeet import transcriber
from keepmeet.server import jobs

from test_transcriber_local_backend import Env, _config, _two_chunks


class Store:
    def __init__(self, job_id: str):
        self.jobs = {job_id: {"job_id": job_id, "title": "Weekly sync", "status": "failed", "tracks": {}}}

    def read(self, job_id):
        job = self.jobs.get(job_id)
        return dict(job) if job else None

    def update(self, job_id, **fields):
        if job_id not in self.jobs:
            return None
        self.jobs[job_id].update(fields)
        return dict(self.jobs[job_id])


def _wire_job(monkeypatch, store: Store, configs: list):
    monkeypatch.setattr(jobs, "load_config", lambda: configs[0])
    monkeypatch.setattr(jobs, "load_settings", lambda config: {"my_name": "Me"})
    monkeypatch.setattr(jobs, "read_job", store.read)
    monkeypatch.setattr(jobs, "update_job", store.update)
    monkeypatch.setattr(
        jobs, "identify_speakers",
        lambda job_id, result, speakers, config, my_name, audio, self_audio: ({s: s for s in speakers}, {}, {}),
    )
    monkeypatch.setattr(jobs, "load_waveform", lambda path: None)
    monkeypatch.setattr(jobs, "build_notes", lambda job: {"notes": "## Notes"})
    monkeypatch.setattr(jobs, "_after_completion", lambda *args, **kwargs: None)
    monkeypatch.setattr(jobs, "notify", lambda *args, **kwargs: None)
    monkeypatch.setattr(jobs, "job_url", lambda job_id: f"/jobs/{job_id}")


# FR-010, AS-6, AS-1: a job that failed with the cloud engine is re-processed in local mode
# through the unchanged job flow (_process -> transcribe_audio) and completes with transcript and notes
def test_fr010_as6_reprocess_cloud_failed_job_in_local_mode_completes(monkeypatch):
    env = Env(monkeypatch, _two_chunks())
    store = Store("job-1")
    configs = [_config("deepinfra", key="di-key")]
    _wire_job(monkeypatch, store, configs)

    def cloud_down(wav, api_key, model, language, prompt):
        raise transcriber.deepinfra.AsrError("DeepInfra transcription failed: HTTP 402")

    monkeypatch.setattr(transcriber.deepinfra, "transcribe", cloud_down)
    jobs._process("job-1", "meeting.wav", "2026-11-30")
    failed = store.jobs["job-1"]
    assert failed["status"] == "failed"
    assert "HTTP 402" in failed["error"]
    assert env.constructed == 0

    configs[0] = _config("local", key="")
    jobs._process("job-1", "meeting.wav", "2026-11-30")
    done = store.jobs["job-1"]

    assert done["status"] == "completed"
    assert env.constructed == 1
    assert env.asr_calls == ["ru", "en"]
    assert done["notes"] == "## Notes"
    assert done["speakers"] == ["SPEAKER_00"]
    assert done["languages"] == {"ru": 0.5, "en": 0.5}
    assert "Привет" in done["raw_transcript"] or done["segments"]


# FR-010: re-process in local mode never calls the cloud engine
def test_fr010_reprocess_in_local_mode_makes_no_cloud_calls(monkeypatch):
    env = Env(monkeypatch, _two_chunks())
    store = Store("job-2")
    _wire_job(monkeypatch, store, [_config("local", key="")])
    cloud_calls = []

    def cloud(wav, api_key, model, language, prompt):
        cloud_calls.append(language)
        raise transcriber.deepinfra.AsrError("no key")

    monkeypatch.setattr(transcriber.deepinfra, "transcribe", cloud)
    jobs._process("job-2", "meeting.wav", "2026-11-30")

    assert cloud_calls == []
    assert store.jobs["job-2"]["status"] == "completed"
    assert env.entered == 1
