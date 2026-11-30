import logging

import numpy as np

from .audio import free_gpu_memory
from .deepinfra import _confidence

logger = logging.getLogger(__name__)


def _normalize(segments: list) -> dict:
    segs = []
    words = []
    for seg in segments:
        segs.append({
            "start": seg.start,
            "end": seg.end,
            "text": seg.text or "",
            "avg_logprob": seg.avg_logprob,
            "no_speech_prob": seg.no_speech_prob,
            "tokens": list(seg.tokens or []),
        })
        for w in seg.words or []:
            raw = w.word or ""
            if raw.strip() and w.start is not None:
                words.append({
                    "word": raw.strip(),
                    "raw": raw,
                    "start": float(w.start),
                    "end": float(w.end if w.end is not None else w.start),
                })
    return {"segments": segs, "words": words, "score": _confidence(segs)}


def _wrap_error(e: Exception):
    from ..transcriber import TranscriptionError

    text = str(e)
    if "out of memory" in text or "CUDA" in text:
        return TranscriptionError(f"Local transcription failed: GPU out of memory ({e})")
    return TranscriptionError(f"Local transcription failed: {e}")


_MODELS: dict = {}


class LocalWhisper:
    def __init__(self, model_name: str, device: str | None = None):
        self.model_name = model_name.removeprefix("whisper-")
        self.device = device
        self._model: object | None = None

    def __enter__(self) -> "LocalWhisper":
        return self

    def __exit__(self, *exc) -> None:
        # Destroying a CTranslate2 CUDA model after word-timestamp transcription aborts the
        # whole process on Windows ("Fatal Python error: Aborted"), so the model is kept in
        # _MODELS for the life of the process; only torch's cache is released for diarization.
        self._model = None
        free_gpu_memory()

    def _build(self):
        import torch
        from faster_whisper import WhisperModel

        device = self.device or ("cuda" if torch.cuda.is_available() else "cpu")
        on_gpu = device == "cuda"
        if not on_gpu:
            logger.warning("Local transcription on CPU will be slow")
        return WhisperModel(
            self.model_name,
            device=device,
            compute_type="int8_float16" if on_gpu else "int8",
        )

    def _load(self):
        if self._model is None:
            key = (self.model_name, self.device)
            if key not in _MODELS:
                _MODELS[key] = self._build()
            self._model = _MODELS[key]
        return self._model

    def _run(self, audio: np.ndarray, language: str, prompt: str | None) -> dict:
        segments, _ = self._load().transcribe(
            audio,
            language=language,
            initial_prompt=prompt or None,
            word_timestamps=True,
            vad_filter=False,
            condition_on_previous_text=False,
        )
        return _normalize(list(segments))

    def transcribe(self, audio: np.ndarray, language: str, prompt: str | None) -> dict:
        try:
            result = self._run(audio, language, prompt)
            if prompt and not result["words"]:
                logger.warning("Empty transcription with prompt, retrying without it")
                result = self._run(audio, language, None)
        except Exception as e:
            raise _wrap_error(e) from e
        result["language"] = language
        return result
