import threading

import numpy as np
import pytest

import keepmeet.asr.local as local_mod
from keepmeet import transcriber
from keepmeet.asr import chunking
from keepmeet.config import Config
from keepmeet.transcriber import TranscriptionError, TranscriptionOptions, transcribe_audio

SAMPLES = np.zeros(16000 * 20, dtype=np.float32)
WORDS = {"ru": "Привет", "en": "hello"}


def _config(backend: str, key: str = "") -> Config:
    return Config(
        hf_token="hf", deepinfra_api_key=key, confluence_base_url="", confluence_email="",
        confluence_api_token="", confluence_space_key="", confluence_parent_page_id=None,
        speaker_profiles_dir="", default_speaker_profile="", graph_client_id="", graph_tenant_id="",
        teams_enabled=False, teams_poll_interval=300, teams_recordings_folder="", asr_backend=backend,
    )


def _result(word: str, score: float, start: float = 0.5, end: float = 0.9) -> dict:
    return {
        "segments": [],
        "words": [{"word": word, "raw": " " + word, "start": start, "end": end}],
        "score": score,
        "language": None,
        "cost": None,
    }


class Env:
    def __init__(self, monkeypatch, chunks, scores=None, asr_error=None):
        self.log: list[str] = []
        self.constructed = 0
        self.entered = 0
        self.asr_calls: list[str] = []
        self.deepinfra_calls: list[str] = []
        self.diarize_calls = 0
        self.captured_words: list[dict] | None = None
        scores = scores or {}
        env = self

        class FakeLocalWhisper:
            def __init__(self, *args, **kwargs):
                env.constructed += 1
                env.log.append("asr_init")

            def __enter__(self):
                env.entered += 1
                env.log.append("asr_enter")
                return self

            def __exit__(self, *exc):
                env.log.append("asr_exit")
                return False

            def transcribe(self, audio, language, prompt):
                assert isinstance(audio, np.ndarray)
                env.asr_calls.append(language)
                env.log.append(f"asr:{language}")
                if asr_error is not None:
                    raise asr_error
                return _result(WORDS[language], scores.get(language, 0.5))

        def fake_deepinfra(wav, api_key, model, language, prompt):
            env.deepinfra_calls.append(language)
            env.log.append(f"deepinfra:{language}")
            return _result(WORDS[language], scores.get(language, 0.5))

        def fake_load_samples(path):
            env.log.append(f"load:{path}")
            return SAMPLES

        def fake_plan(samples, options):
            env.log.append("plan")
            return list(chunks)

        def fake_self_regions(mic, system):
            env.log.append("self_regions")
            return []

        def fake_diarize(waveform, hf_token, self_regions, *args, **kwargs):
            env.diarize_calls += 1
            env.log.append("diarize")
            return [{"start": 0.0, "end": 20.0, "speaker": "SPEAKER_00"}]

        def fake_assign(turns, words):
            env.captured_words = [dict(w) for w in words]
            return [{"speaker": "SPEAKER_00", "start": 0.0, "end": 20.0, "text": "x", "words": words}]

        monkeypatch.setattr(local_mod, "LocalWhisper", FakeLocalWhisper)
        monkeypatch.setattr(transcriber, "LocalWhisper", FakeLocalWhisper, raising=False)
        monkeypatch.setattr(transcriber.deepinfra, "transcribe", fake_deepinfra)
        monkeypatch.setattr(
            transcriber, "_load_options",
            lambda config: TranscriptionOptions(
                model="openai/whisper-large-v3", languages=["ru", "en"], names=[], terms=[],
            ),
        )
        monkeypatch.setattr(transcriber, "load_samples", fake_load_samples)
        monkeypatch.setattr(transcriber, "_plan_chunks", fake_plan)
        monkeypatch.setattr(transcriber, "detect_self_regions", fake_self_regions)
        monkeypatch.setattr(transcriber, "diarize", fake_diarize)
        monkeypatch.setattr(transcriber, "as_waveform", lambda s: s)
        monkeypatch.setattr(transcriber, "assign_speakers", fake_assign)

    def stage(self, name):
        self.log.append(f"stage:{name}")


def _two_chunks():
    return [
        chunking.Chunk(spans=[(1.0, 3.0)], language="ru"),
        chunking.Chunk(spans=[(10.0, 12.0)], language="en"),
    ]


EXPECTED_TWO_CHUNK_WORDS = [
    {"word": "Привет", "raw": " Привет", "start": 1.5, "end": 1.9, "language": "ru"},
    {"word": "hello", "raw": " hello", "start": 10.5, "end": 10.9, "language": "en"},
]


# U3 (a) / FR-005, FR-006, FR-002, AS-1, AS-2
def test_u3a_local_backend_without_key_transcribes_all_chunks_in_one_model_block(monkeypatch):
    env = Env(monkeypatch, _two_chunks())
    result = transcribe_audio("meeting.wav", _config("local", key=""), on_stage=env.stage)

    assert env.constructed == 1
    assert env.entered == 1
    assert env.asr_calls == ["ru", "en"]
    assert env.deepinfra_calls == []
    assert env.captured_words == EXPECTED_TWO_CHUNK_WORDS
    assert result.languages == {"ru": 0.5, "en": 0.5}
    assert result.segments[0]["speaker"] == "SPEAKER_00"


# U3 (b) / FR-005, AS-2: ambiguous chunk recognised once per candidate, higher score wins
def test_u3b_local_ambiguous_chunk_picks_higher_score_language(monkeypatch):
    chunk = chunking.Chunk(spans=[(2.0, 4.0)], language="ru", candidates=["ru", "en"])
    env = Env(monkeypatch, [chunk], scores={"ru": 0.4, "en": 0.8})
    transcribe_audio("meeting.wav", _config("local"), on_stage=env.stage)

    assert sorted(env.asr_calls) == ["en", "ru"]
    assert env.deepinfra_calls == []
    assert env.captured_words == [
        {"word": "hello", "raw": " hello", "start": 2.5, "end": 2.9, "language": "en"},
    ]


# U3 (c) / FR-007, FR-006: ASR model released before any diarization work starts
def test_u3c_local_diarization_starts_only_after_asr_model_exited(monkeypatch):
    env = Env(monkeypatch, _two_chunks())
    transcribe_audio(
        "meeting.wav", _config("local"), on_stage=env.stage,
        system_track="system.wav", mic_track="mic.wav",
    )
    log = env.log

    assert log.count("asr_enter") == 1 and log.count("asr_exit") == 1
    assert log.index("stage:transcribing") < log.index("plan") < log.index("asr_init")
    exit_at = log.index("asr_exit")
    assert all(log.index(f"asr:{lang}") < exit_at for lang in ("ru", "en"))
    for event in ("load:system.wav", "load:mic.wav", "self_regions", "stage:diarizing", "diarize"):
        assert event in log, event
        assert log.index(event) > exit_at, (event, log)
    assert log.index("stage:diarizing") < log.index("diarize")


# U3 (d) / FR-006: ASR failure propagates as TranscriptionError, model released, no diarization
def test_u3d_local_asr_failure_raises_and_skips_diarization(monkeypatch):
    env = Env(monkeypatch, _two_chunks(), asr_error=TranscriptionError("Local transcription failed: boom"))
    with pytest.raises(TranscriptionError, match="boom"):
        transcribe_audio("meeting.wav", _config("local"), on_stage=env.stage)

    assert env.diarize_calls == 0
    assert "asr_exit" in env.log
    assert "stage:diarizing" not in env.log
    assert env.deepinfra_calls == []


# U3 (d) / FR-006: a non-TranscriptionError from the local model is wrapped too
def test_u3d_local_unexpected_error_is_wrapped_in_transcription_error(monkeypatch):
    env = Env(monkeypatch, _two_chunks(), asr_error=RuntimeError("CUDA failure"))
    with pytest.raises(TranscriptionError, match="CUDA failure"):
        transcribe_audio("meeting.wav", _config("local"), on_stage=env.stage)

    assert env.diarize_calls == 0
    assert "asr_exit" in env.log


# U3: diarization failure in local mode keeps the existing message
def test_u3_local_diarization_failure_raises_diarization_failed(monkeypatch):
    env = Env(monkeypatch, _two_chunks())

    def broken(*args, **kwargs):
        raise RuntimeError("pyannote down")

    monkeypatch.setattr(transcriber, "diarize", broken)
    with pytest.raises(TranscriptionError, match=r"^Diarization failed: pyannote down"):
        transcribe_audio("meeting.wav", _config("local"), on_stage=env.stage)
    assert env.asr_calls == ["ru", "en"]
    assert env.log.index("asr_exit") < env.log.index("stage:diarizing")


# U3 (e) / EC-4: no speech -> model never constructed (control run proves the fake is wired)
def test_u3e_no_speech_never_constructs_local_model(monkeypatch):
    control = Env(monkeypatch, _two_chunks())
    transcribe_audio("meeting.wav", _config("local"), on_stage=control.stage)
    assert control.constructed == 1

    env = Env(monkeypatch, [])
    result = transcribe_audio("meeting.wav", _config("local"), on_stage=env.stage)
    assert env.constructed == 0
    assert env.diarize_calls == 0
    assert result.segments == []
    assert result.language == "ru"


# U3 (f) / FR-009: deepinfra backend keeps per-chunk cloud calls running alongside diarization
def test_u3f_deepinfra_backend_calls_cloud_per_chunk_concurrently_with_diarize(monkeypatch):
    env = Env(monkeypatch, _two_chunks())
    diarize_started = threading.Event()
    overlapped: list[bool] = []
    fns: list[object] = []
    lock = threading.Lock()

    def blocking_deepinfra(wav, api_key, model, language, prompt):
        assert isinstance(wav, (bytes, bytearray))
        assert api_key == "di-key"
        seen = diarize_started.wait(timeout=5)
        with lock:
            overlapped.append(seen)
            env.deepinfra_calls.append(language)
        return _result(WORDS[language], 0.5)

    def diarize_marking(waveform, hf_token, self_regions, *args, **kwargs):
        diarize_started.set()
        env.diarize_calls += 1
        return [{"start": 0.0, "end": 20.0, "speaker": "SPEAKER_00"}]

    original_chunk = transcriber._transcribe_chunk

    def spy_chunk(samples, chunk, options, transcribe_fn):
        fns.append(transcribe_fn)
        return original_chunk(samples, chunk, options, transcribe_fn)

    monkeypatch.setattr(transcriber.deepinfra, "transcribe", blocking_deepinfra)
    monkeypatch.setattr(transcriber, "diarize", diarize_marking)
    monkeypatch.setattr(transcriber, "_transcribe_chunk", spy_chunk)

    transcribe_audio("meeting.wav", _config("deepinfra", key="di-key"), on_stage=env.stage)

    assert sorted(env.deepinfra_calls) == ["en", "ru"]
    assert overlapped == [True, True]
    assert env.diarize_calls == 1
    assert env.constructed == 0
    assert len(fns) == 2 and all(callable(fn) for fn in fns)
    assert env.captured_words == EXPECTED_TWO_CHUNK_WORDS


# U3 / FR-009: deepinfra AsrError still maps to TranscriptionError
def test_u3f_deepinfra_asr_error_maps_to_transcription_error(monkeypatch):
    env = Env(monkeypatch, _two_chunks())
    fns: list[object] = []

    def failing(wav, api_key, model, language, prompt):
        raise transcriber.deepinfra.AsrError("quota exceeded")

    original_chunk = transcriber._transcribe_chunk

    def spy_chunk(samples, chunk, options, transcribe_fn):
        fns.append(transcribe_fn)
        return original_chunk(samples, chunk, options, transcribe_fn)

    monkeypatch.setattr(transcriber.deepinfra, "transcribe", failing)
    monkeypatch.setattr(transcriber, "_transcribe_chunk", spy_chunk)
    with pytest.raises(TranscriptionError, match="quota exceeded"):
        transcribe_audio("meeting.wav", _config("deepinfra", key="di-key"), on_stage=env.stage)
    assert env.constructed == 0
    assert fns and all(callable(fn) for fn in fns)


# U3: _transcribe_chunk takes transcribe_fn(audio, language, prompt); one call per candidate
def test_u3_transcribe_chunk_uses_transcribe_fn_once_per_candidate(monkeypatch):
    calls = []

    def no_cloud(*args, **kwargs):
        raise AssertionError("deepinfra.transcribe must not be called when transcribe_fn is given")

    monkeypatch.setattr(transcriber.deepinfra, "transcribe", no_cloud)

    def fn(audio, language, prompt):
        calls.append((type(audio), language))
        return _result(WORDS[language], {"ru": 0.9, "en": 0.3}[language])

    options = TranscriptionOptions(model="m", languages=["ru", "en"], names=[], terms=[])
    chunk = chunking.Chunk(spans=[(1.0, 3.0)], language="ru", candidates=["ru", "en"])
    words = transcriber._transcribe_chunk(SAMPLES, chunk, options, fn)

    assert calls == [(np.ndarray, "ru"), (np.ndarray, "en")]
    assert words == [{"word": "Привет", "raw": " Привет", "start": 1.5, "end": 1.9, "language": "ru"}]
