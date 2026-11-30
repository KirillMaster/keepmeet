"""Acceptance tests for U2: keepmeet.asr.local.LocalWhisper (FR-003, FR-004, FR-005, FR-006)."""

import importlib
import logging
import re
import sys
import tomllib
import types
from pathlib import Path

import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
AUDIO = np.zeros(16000, dtype=np.float32)


def _word(text, start, end, probability=0.9):
    return types.SimpleNamespace(word=text, start=start, end=end, probability=probability)


def _segment(text, start, end, words, avg_logprob=-0.2, no_speech_prob=0.05, tokens=(1, 2, 3)):
    return types.SimpleNamespace(
        id=0,
        seek=0,
        start=start,
        end=end,
        text=text,
        tokens=list(tokens),
        avg_logprob=avg_logprob,
        compression_ratio=1.2,
        no_speech_prob=no_speech_prob,
        temperature=0.0,
        words=list(words),
    )


class FakeModel:
    def __init__(self, registry, args, kwargs):
        self.registry = registry
        self.args = args
        self.kwargs = kwargs
        self.calls = []

    def transcribe(self, audio=None, **kwargs):
        self.calls.append(kwargs)
        self.registry.transcribe_calls.append(kwargs)
        if self.registry.transcribe_error is not None:
            raise self.registry.transcribe_error
        responses = self.registry.responses
        segments = responses.pop(0) if len(responses) > 1 else responses[0]
        info = types.SimpleNamespace(language=kwargs.get("language"), language_probability=1.0)
        if self.registry.iter_error is not None:
            err = self.registry.iter_error

            def gen():
                raise err
                yield  # pragma: no cover

            return gen(), info
        return iter(list(segments)), info


class Registry:
    def __init__(self):
        self.models = []
        self.transcribe_calls = []
        self.responses = [[_segment(" Привет", 0.0, 0.5, [_word(" Привет", 0.1, 0.4)])]]
        self.load_error = None
        self.transcribe_error = None
        self.iter_error = None
        self.cuda = True
        self.free_calls = 0

    def whisper_model(self, *args, **kwargs):
        if self.load_error is not None:
            self.models.append(None)
            raise self.load_error
        model = FakeModel(self, args, kwargs)
        self.models.append(model)
        return model

    def model_name(self, model):
        if model.args:
            return model.args[0]
        return model.kwargs.get("model_size_or_path")


@pytest.fixture
def reg(monkeypatch):
    registry = Registry()

    class WhisperModel:
        def __new__(cls, *args, **kwargs):
            return registry.whisper_model(*args, **kwargs)

    fake_fw = types.ModuleType("faster_whisper")
    fake_fw.WhisperModel = WhisperModel
    fake_torch = types.ModuleType("torch")
    fake_torch.cuda = types.SimpleNamespace(
        is_available=lambda: registry.cuda,
        empty_cache=lambda: None,
    )
    monkeypatch.setitem(sys.modules, "faster_whisper", fake_fw)
    monkeypatch.setitem(sys.modules, "torch", fake_torch)
    registry.fake_fw = fake_fw
    registry.fake_torch = fake_torch
    registry.WhisperModel = WhisperModel
    return registry


def _local(monkeypatch, reg):
    """Import the module under test and wire the fakes into it (works for lazy or top-level imports)."""
    local = importlib.import_module("keepmeet.asr.local")
    audio = importlib.import_module("keepmeet.asr.audio")

    def free():
        reg.free_calls += 1

    monkeypatch.setattr(local, "free_gpu_memory", free, raising=False)
    monkeypatch.setattr(audio, "free_gpu_memory", free)
    if hasattr(local, "WhisperModel"):
        monkeypatch.setattr(local, "WhisperModel", reg.WhisperModel)
    if hasattr(local, "faster_whisper"):
        monkeypatch.setattr(local, "faster_whisper", reg.fake_fw)
    if hasattr(local, "torch"):
        monkeypatch.setattr(local, "torch", reg.fake_torch)
    return local


def _transcription_error():
    return importlib.import_module("keepmeet.transcriber").TranscriptionError


# ---------- FR-003: model mapping and device / compute_type ----------

@pytest.mark.parametrize(
    "name, expected",
    [("whisper-large-v3", "large-v3"), ("whisper-large-v3-turbo", "large-v3-turbo")],
)
def test_fr003_model_name_mapping(monkeypatch, reg, name, expected):
    local = _local(monkeypatch, reg)
    with local.LocalWhisper(name) as asr:
        asr.transcribe(AUDIO, "ru", None)
    assert len(reg.models) == 1
    assert reg.model_name(reg.models[0]) == expected


def test_fr003_cuda_device_and_int8_float16(monkeypatch, reg):
    reg.cuda = True
    local = _local(monkeypatch, reg)
    with local.LocalWhisper("whisper-large-v3") as asr:
        asr.transcribe(AUDIO, "ru", None)
    assert reg.models[0].kwargs["device"] == "cuda"
    assert reg.models[0].kwargs["compute_type"] == "int8_float16"


def test_fr003_cpu_fallback_int8_and_warning(monkeypatch, reg, caplog):
    reg.cuda = False
    local = _local(monkeypatch, reg)
    with caplog.at_level(logging.WARNING):
        with local.LocalWhisper("whisper-large-v3") as asr:
            asr.transcribe(AUDIO, "ru", None)
    assert reg.models[0].kwargs["device"] == "cpu"
    assert reg.models[0].kwargs["compute_type"] == "int8"
    assert any(r.levelno == logging.WARNING for r in caplog.records)


def test_fr003_explicit_device_overrides_detection(monkeypatch, reg):
    reg.cuda = True
    local = _local(monkeypatch, reg)
    with local.LocalWhisper("whisper-large-v3", device="cpu") as asr:
        asr.transcribe(AUDIO, "ru", None)
    assert reg.models[0].kwargs["device"] == "cpu"
    assert reg.models[0].kwargs["compute_type"] == "int8"


def test_fr003_cuda_load_error_not_retried_on_cpu(monkeypatch, reg):
    reg.cuda = True
    reg.load_error = RuntimeError("cannot load model")
    local = _local(monkeypatch, reg)
    with pytest.raises(_transcription_error()) as exc:
        with local.LocalWhisper("whisper-large-v3") as asr:
            asr.transcribe(AUDIO, "ru", None)
    assert len(reg.models) == 1
    assert str(exc.value) == "Local transcription failed: cannot load model"


# ---------- FR-006: lazy load once per with-block, release on exit ----------

def test_fr006_lazy_load_not_on_enter(monkeypatch, reg):
    local = _local(monkeypatch, reg)
    with local.LocalWhisper("whisper-large-v3"):
        assert reg.models == []
    assert reg.models == []


def test_fr006_model_built_once_for_several_calls(monkeypatch, reg):
    local = _local(monkeypatch, reg)
    with local.LocalWhisper("whisper-large-v3") as asr:
        asr.transcribe(AUDIO, "ru", None)
        asr.transcribe(AUDIO, "en", None)
        asr.transcribe(AUDIO, "ru", "Кирилл")
    assert len(reg.models) == 1
    assert len(reg.transcribe_calls) == 3


def test_fr006_exit_releases_model_and_frees_gpu(monkeypatch, reg):
    local = _local(monkeypatch, reg)
    asr = local.LocalWhisper("whisper-large-v3")
    with asr as entered:
        assert entered is asr
        asr.transcribe(AUDIO, "ru", None)
        assert asr._model is not None
        assert reg.free_calls == 0
    assert asr._model is None
    assert reg.free_calls == 1


def test_fr006_exit_releases_on_exception_and_propagates(monkeypatch, reg):
    local = _local(monkeypatch, reg)
    asr = local.LocalWhisper("whisper-large-v3")
    with pytest.raises(KeyError):
        with asr:
            asr.transcribe(AUDIO, "ru", None)
            raise KeyError("boom")
    assert asr._model is None
    assert reg.free_calls == 1


def test_fr006_exit_releases_on_transcription_error(monkeypatch, reg):
    reg.transcribe_error = ValueError("bad audio")
    local = _local(monkeypatch, reg)
    asr = local.LocalWhisper("whisper-large-v3")
    with pytest.raises(_transcription_error()):
        with asr:
            asr.transcribe(AUDIO, "ru", None)
    assert asr._model is None
    assert reg.free_calls == 1


# Model is cached per process: destroying a CTranslate2 CUDA model aborts the process on Windows.
def test_fr006_new_with_block_reuses_cached_model(monkeypatch, reg):
    local = _local(monkeypatch, reg)
    asr = local.LocalWhisper("whisper-large-v3")
    with asr:
        asr.transcribe(AUDIO, "ru", None)
    with asr:
        asr.transcribe(AUDIO, "ru", None)
    assert len(reg.models) == 1
    assert reg.free_calls == 2


# ---------- FR-004: language and prompt passed; retry without prompt ----------

def test_fr004_kwargs_passed_to_model(monkeypatch, reg):
    local = _local(monkeypatch, reg)
    with local.LocalWhisper("whisper-large-v3") as asr:
        asr.transcribe(AUDIO, "ru", "Кирилл, keepmeet")
    kw = reg.transcribe_calls[0]
    assert kw["language"] == "ru"
    assert kw["initial_prompt"] == "Кирилл, keepmeet"
    assert kw["word_timestamps"] is True
    assert kw["vad_filter"] is False
    assert kw["condition_on_previous_text"] is False


def test_fr004_prompt_passed_to_turbo_too(monkeypatch, reg):
    local = _local(monkeypatch, reg)
    with local.LocalWhisper("whisper-large-v3-turbo") as asr:
        asr.transcribe(AUDIO, "en", "Kirill")
    assert reg.transcribe_calls[0]["initial_prompt"] == "Kirill"
    assert reg.transcribe_calls[0]["language"] == "en"


@pytest.mark.parametrize("prompt", [None, ""])
def test_fr004_empty_prompt_becomes_none(monkeypatch, reg, prompt):
    local = _local(monkeypatch, reg)
    with local.LocalWhisper("whisper-large-v3") as asr:
        asr.transcribe(AUDIO, "ru", prompt)
    assert len(reg.transcribe_calls) == 1
    assert "initial_prompt" in reg.transcribe_calls[0]
    assert reg.transcribe_calls[0]["initial_prompt"] is None


def test_fr004_retry_without_prompt_when_no_words(monkeypatch, reg):
    reg.responses = [
        [_segment(" ", 0.0, 0.5, [])],
        [_segment(" Привет", 0.0, 0.5, [_word(" Привет", 0.1, 0.4)])],
    ]
    local = _local(monkeypatch, reg)
    with local.LocalWhisper("whisper-large-v3") as asr:
        result = asr.transcribe(AUDIO, "ru", "Кирилл")
    assert len(reg.transcribe_calls) == 2
    assert reg.transcribe_calls[0]["initial_prompt"] == "Кирилл"
    assert reg.transcribe_calls[1]["initial_prompt"] is None
    assert reg.transcribe_calls[1]["language"] == "ru"
    assert len(reg.models) == 1
    assert [w["word"] for w in result["words"]] == ["Привет"]


def test_fr004_no_retry_without_prompt(monkeypatch, reg):
    reg.responses = [[_segment(" ", 0.0, 0.5, [])]]
    local = _local(monkeypatch, reg)
    with local.LocalWhisper("whisper-large-v3") as asr:
        result = asr.transcribe(AUDIO, "ru", None)
    assert len(reg.transcribe_calls) == 1
    assert result["words"] == []


def test_fr004_no_retry_when_words_present(monkeypatch, reg):
    local = _local(monkeypatch, reg)
    with local.LocalWhisper("whisper-large-v3") as asr:
        asr.transcribe(AUDIO, "ru", "Кирилл")
    assert len(reg.transcribe_calls) == 1


# ---------- FR-005: result shape ----------

def test_fr005_result_shape_words_and_segments(monkeypatch, reg):
    reg.responses = [[
        _segment(" Привет мир", 0.0, 1.0,
                 [_word(" Привет", 0.1, 0.4), _word(" мир", 0.5, 0.9)],
                 avg_logprob=-0.2, no_speech_prob=0.05, tokens=(1, 2, 3)),
        _segment(" Да", 1.0, 1.5, [_word(" Да", 1.1, 1.3)],
                 avg_logprob=-0.5, no_speech_prob=0.3, tokens=(7,)),
    ]]
    local = _local(monkeypatch, reg)
    with local.LocalWhisper("whisper-large-v3") as asr:
        result = asr.transcribe(AUDIO, "ru", None)

    assert {"segments", "words", "score", "language"} <= set(result)
    assert result["language"] == "ru"
    assert result["words"] == [
        {"word": "Привет", "raw": " Привет", "start": 0.1, "end": 0.4},
        {"word": "мир", "raw": " мир", "start": 0.5, "end": 0.9},
        {"word": "Да", "raw": " Да", "start": 1.1, "end": 1.3},
    ]
    for w in result["words"]:
        assert type(w["start"]) is float and type(w["end"]) is float

    segs = result["segments"]
    assert len(segs) == 2
    assert isinstance(segs[0], dict)
    expected = [
        {"start": 0.0, "end": 1.0, "text": " Привет мир", "avg_logprob": -0.2, "no_speech_prob": 0.05, "tokens": [1, 2, 3]},
        {"start": 1.0, "end": 1.5, "text": " Да", "avg_logprob": -0.5, "no_speech_prob": 0.3, "tokens": [7]},
    ]
    for seg, exp in zip(segs, expected):
        for key, value in exp.items():
            assert key in seg, key
            assert seg[key] == value, key
        assert list(seg["tokens"]) == exp["tokens"]

    assert result["score"] == pytest.approx((-0.2 * 3 + -0.5 * 1) / 4)


def test_fr005_score_matches_deepinfra_confidence(monkeypatch, reg):
    from keepmeet.asr import deepinfra

    local = _local(monkeypatch, reg)
    with local.LocalWhisper("whisper-large-v3") as asr:
        result = asr.transcribe(AUDIO, "ru", None)
    assert result["score"] == deepinfra._confidence(result["segments"])
    assert result["score"] == pytest.approx(-0.2)


def test_fr005_language_is_requested_not_detected(monkeypatch, reg):
    local = _local(monkeypatch, reg)
    with local.LocalWhisper("whisper-large-v3") as asr:
        result = asr.transcribe(AUDIO, "kk", None)
    assert result["language"] == "kk"


def test_fr005_empty_and_startless_words_dropped(monkeypatch, reg):
    reg.responses = [[
        _segment(" a b", 0.0, 2.0, [
            _word(" ", 0.0, 0.1),
            _word("", 0.1, 0.2),
            _word(" nostart", None, 0.5),
            _word(" ok", 0.6, 0.9),
        ]),
    ]]
    local = _local(monkeypatch, reg)
    with local.LocalWhisper("whisper-large-v3") as asr:
        result = asr.transcribe(AUDIO, "en", None)
    assert result["words"] == [{"word": "ok", "raw": " ok", "start": 0.6, "end": 0.9}]


def test_fr005_cleanup_noise_filter_works_on_local_segments(monkeypatch, reg):
    from keepmeet.asr import cleanup

    reg.responses = [[
        _segment(" Привет", 0.0, 0.5, [_word(" Привет", 0.1, 0.4)], avg_logprob=-0.1, no_speech_prob=0.01),
    ]]
    local = _local(monkeypatch, reg)
    with local.LocalWhisper("whisper-large-v3") as asr:
        result = asr.transcribe(AUDIO, "ru", None)
    assert cleanup._segment_is_noise(result["segments"][0]) is False


# ---------- Errors ----------

def test_errors_oom_on_load_wrapped(monkeypatch, reg):
    reg.load_error = RuntimeError("CUDA failed with error out of memory")
    local = _local(monkeypatch, reg)
    with pytest.raises(_transcription_error()) as exc:
        with local.LocalWhisper("whisper-large-v3") as asr:
            asr.transcribe(AUDIO, "ru", None)
    assert str(exc.value) == (
        "Local transcription failed: GPU out of memory (CUDA failed with error out of memory)"
    )


def test_errors_oom_on_transcribe_wrapped(monkeypatch, reg):
    reg.transcribe_error = RuntimeError("out of memory")
    local = _local(monkeypatch, reg)
    with pytest.raises(_transcription_error()) as exc:
        with local.LocalWhisper("whisper-large-v3") as asr:
            asr.transcribe(AUDIO, "ru", None)
    assert str(exc.value) == "Local transcription failed: GPU out of memory (out of memory)"


def test_errors_cuda_message_is_gpu_error(monkeypatch, reg):
    reg.iter_error = RuntimeError("CUDA error: device-side assert")
    local = _local(monkeypatch, reg)
    with pytest.raises(_transcription_error()) as exc:
        with local.LocalWhisper("whisper-large-v3") as asr:
            asr.transcribe(AUDIO, "ru", None)
    assert str(exc.value) == "Local transcription failed: GPU out of memory (CUDA error: device-side assert)"


def test_errors_generic_wrapped(monkeypatch, reg):
    reg.transcribe_error = ValueError("bad audio")
    local = _local(monkeypatch, reg)
    with pytest.raises(_transcription_error()) as exc:
        with local.LocalWhisper("whisper-large-v3") as asr:
            asr.transcribe(AUDIO, "ru", None)
    assert str(exc.value) == "Local transcription failed: bad audio"


def test_errors_lazy_segment_iteration_error_wrapped(monkeypatch, reg):
    reg.iter_error = OSError("disk read failed")
    local = _local(monkeypatch, reg)
    with pytest.raises(_transcription_error()) as exc:
        with local.LocalWhisper("whisper-large-v3") as asr:
            asr.transcribe(AUDIO, "ru", None)
    assert str(exc.value) == "Local transcription failed: disk read failed"


# ---------- pyproject.toml ----------

def test_pyproject_has_faster_whisper_and_keeps_whisperx():
    data = tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    deps = data["project"]["dependencies"]
    names = [re.split(r"[\s<>=!~;\[@]", d.strip(), maxsplit=1)[0].lower().replace("_", "-") for d in deps]
    assert "faster-whisper" in names
    assert "whisperx" in names
