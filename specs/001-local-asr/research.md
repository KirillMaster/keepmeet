# Research: local ASR

- **Engine** — Decision: faster-whisper `large-v3` (and `large-v3-turbo` when settings model is the turbo one), `compute_type=int8_float16` on CUDA, `int8` on CPU. Rationale: same weights as DeepInfra's whisper-large-v3, already a dependency, ~3 GB VRAM. Alternatives: openai-whisper (slower, fp16 ~10 GB), whisperX batched (more VRAM, extra alignment not needed).
- **Model name mapping** — settings `transcription.model` holds DeepInfra ids like `openai/whisper-large-v3`; strip the `openai/whisper-` prefix to get the faster-whisper name.
- **Output shape** — `model.transcribe(audio, language=, initial_prompt=, word_timestamps=True, vad_filter=False, beam_size=5)`; map segments to `{text, avg_logprob, tokens}` and words to `{word, raw, start, end}`; reuse deepinfra `_confidence` semantics so ambiguous-chunk arbitration is comparable.
- **Input** — pass float32 16 kHz numpy (chunking.render output) directly, no WAV round-trip.
- **VRAM** — run all chunks first inside a `with LocalWhisper(...)` block, release (`free_gpu_memory`), then diarize. Language detector (`medium`) is already released before transcription.
- **No GPU** — fall back to CPU with warning (EC-1).
