<!-- GENERATED FILE — DO NOT EDIT BY HAND.
     This file is rendered from the corresponding .yaml artifact and will be
     overwritten the next time it is regenerated. Edit the .yaml source instead. -->

# Tasks: Local speech transcription on the user's GPU

## `T001` Add asr.backend config with optional DeepInfra key [US2]

Extend Config with asr_backend ('local'|'deepinfra', default 'local') read from config.yaml key asr.backend; require DEEPINFRA_API_KEY only when backend is deepinfra.

**Context**: Local users must be able to start the app without a cloud key; cloud users keep the current strict check.

- **Depends on**: —
- **Requirements**: FR-001, FR-002
- **Entities**: —
- **Contracts**: —

**Steps**:

1. **Write failing tests** — tests/test_local_asr.py: load_config with no asr section and no DEEPINFRA_API_KEY -> asr_backend == 'local', no error; with asr.backend: deepinfra and no key -> ConfigError mentioning DEEPINFRA_API_KEY; invalid value -> ConfigError. Use tmp_path config.yaml and monkeypatch env (HF_TOKEN set). Check load_config signature in src/keepmeet/config.py for how the yaml path is passed.
2. **Implement** — src/keepmeet/config.py: add field asr_backend: str = 'local' to Config dataclass (with default, placed after required fields); parse cfg.get('asr', {}).get('backend', 'local'); validate in {'local','deepinfra'}; raise missing-key ConfigError only for deepinfra. Add `asr:\n  backend: local` with comment-free example to config.yaml.example.

**Technical Notes**:

- `src/keepmeet/config.py`: Currently raises ConfigError when DEEPINFRA_API_KEY is empty (around line 53).

**Acceptance Criteria**:

- [ ] `AC-1` New config tests pass; existing tests pass.

**Test Scenarios**:

- `TS-1` (unit)
  - Given: config.yaml without asr section; no DEEPINFRA_API_KEY
  - When: load_config()
  - Then: asr_backend is 'local'; no exception
  - Verification: automated

## `T002` Implement local faster-whisper ASR module [P] [US1]

Create src/keepmeet/asr/local.py with LocalWhisper context manager that loads a faster-whisper model once and returns chunk results in the same normalized dict shape as asr/deepinfra.transcribe.

**Context**: Core of local transcription; must keep the existing result shape so time mapping, ambiguous-language arbitration and cleanup are unchanged.

- **Depends on**: —
- **Requirements**: FR-003, FR-004, FR-005, FR-006
- **Entities**: —
- **Contracts**: —

**Steps**:

1. **Write failing tests with a fake model** — tests/test_local_asr.py: monkeypatch LocalWhisper._create_model to return a fake whose transcribe(audio, **kw) records kwargs and returns (iter([seg]), info) where seg has .text, .avg_logprob, .tokens, .words=[w(.word ' Привет', .start 0.1, .end 0.4, .probability 0.9)]. Assert result keys segments/words/score/language/cost, words[0] == {'word':'Привет','raw':' Привет','start':0.1,'end':0.4}, kwargs include language, initial_prompt, word_timestamps=True; model created once for two transcribe calls; __exit__ drops model and calls free_gpu_memory (monkeypatch keepmeet.asr.local.free_gpu_memory).
2. **Implement module** — class LocalWhisper(model_id: str): model name = model_id.split('/')[-1].removeprefix('whisper-') (e.g. 'openai/whisper-large-v3' -> 'large-v3', 'large-v3-turbo' kept); _create_model uses faster_whisper.WhisperModel(name, device='cuda' if torch.cuda.is_available() else 'cpu', compute_type='int8_float16' if cuda else 'int8') and logs a warning on CPU. transcribe(audio: np.ndarray float32 16k, language, prompt) -> dict: model.transcribe(audio, language=language, initial_prompt=prompt or None, word_timestamps=True, vad_filter=False, beam_size=5, condition_on_previous_text=False); materialize segments; segments -> {'text', 'avg_logprob', 'tokens', 'start', 'end'}; words -> {'word': w.word.strip(), 'raw': w.word, 'start', 'end'} skipping blank; score via deepinfra._confidence(segments); language=language; cost=None. __enter__/__exit__ like asr/language.LanguageDetector (set _model None, free_gpu_memory()).

**Technical Notes**:

- `src/keepmeet/asr/language.py`: Reference pattern for lazy WhisperModel load and free_gpu_memory on exit.
- `src/keepmeet/asr/deepinfra.py`: _normalize/_confidence define the result shape to mirror.

**Acceptance Criteria**:

- [ ] `AC-1` Fake-model tests pass without GPU or network.

**Test Scenarios**:

- `TS-1` (unit)
  - Given: fake model
  - When: transcribe called twice in one with-block
  - Then: model created once; result shape matches deepinfra normalized dict; model released on exit
  - Verification: automated

## `T003` Route transcriber through the local backend [US1]

In transcriber.transcribe_audio, when config.asr_backend == 'local', transcribe all chunks sequentially inside one LocalWhisper block, release it, then run diarization; keep the deepinfra thread-pool path unchanged.

**Context**: Keeps peak VRAM under 8 GB by never holding ASR and pyannote at the same time.

- **Depends on**: T001, T002
- **Requirements**: FR-005, FR-006, FR-007, FR-009, FR-010
- **Entities**: —
- **Contracts**: —

**Steps**:

1. **Refactor chunk transcription to accept a transcribe function** — src/keepmeet/transcriber.py: change _transcribe_chunk(samples, chunk, options, transcribe_fn) where transcribe_fn(audio_np, wav_bytes_factory?, language, prompt) — simplest: transcribe_fn(audio, language, prompt) -> dict; for deepinfra pass lambda audio, lang, prompt: deepinfra.transcribe(to_wav_bytes(audio), api_key, options.model, lang, prompt) (compute wav once per chunk by caching in closure if desired). Keep all post-processing identical.
2. **Add local branch** — If config.asr_backend == 'local': stage('transcribing'); with LocalWhisper(options.model) as asr: words = [w for c in chunks for w in _transcribe_chunk(samples, c, options, asr.transcribe)]; then stage('diarizing') and run the existing self_regions/diarize code (outside the with-block). Wrap local errors into TranscriptionError. Else: existing ThreadPoolExecutor path.
3. **Test** — tests/test_local_asr.py: monkeypatch transcriber internals (load_samples, _plan_chunks, _load_options, diarize, detect_self_regions, assign_speakers as needed — read transcribe_audio first) and LocalWhisper with a fake recording call order; assert all ASR calls happen before diarize is called and the fake was exited before diarize. Keep the test tolerant to the exact rest of the pipeline by stubbing heavy calls.

**Technical Notes**:

- `src/keepmeet/transcriber.py`: transcribe_audio currently submits chunks to ThreadPoolExecutor then diarizes concurrently.

**Acceptance Criteria**:

- [ ] `AC-1` Order test passes; existing tests pass; deepinfra path untouched in behaviour.

**Test Scenarios**:

- `TS-1` (unit)
  - Given: asr_backend local; fake LocalWhisper and fake diarize
  - When: transcribe_audio runs
  - Then: all chunk ASR calls precede diarize; LocalWhisper exited before diarize
  - Verification: automated

## `T004` Show ASR backend in keepmeet check [P] [US2]

cli check prints '[OK] ASR backend: local' (or deepinfra) and only fails on a missing DeepInfra key when backend is deepinfra.

**Context**: The health check must not fail for local users and should tell which engine runs.

- **Depends on**: T001
- **Requirements**: FR-008
- **Entities**: —
- **Contracts**: —

**Steps**:

1. **Edit check command** — src/keepmeet/cli.py check: before the DeepInfra block print backend; wrap the DeepInfra key check in `if config and config.asr_backend == 'deepinfra'`; for local print '[OK] Local ASR: faster-whisper on cuda|cpu' using torch.cuda.is_available().
2. **Test** — tests/test_local_asr.py: click.testing.CliRunner invoke check with monkeypatched load_config returning a local Config without key; assert 'ASR backend: local' in output and 'DEEPINFRA_API_KEY not set' not in output.

**Technical Notes**:

- `src/keepmeet/cli.py`: check command around lines 220-262.

**Acceptance Criteria**:

- [ ] `AC-1` CLI test passes.

**Test Scenarios**:

- `TS-1` (unit)
  - Given: local config without DeepInfra key
  - When: keepmeet check
  - Then: shows ASR backend: local; no DeepInfra failure line
  - Verification: automated

## `T005` Document local backend and run full suite [US3]

README configuration section mentions asr.backend (local default, deepinfra optional); run uv run pytest -q.

**Context**: Users of the fork need to know local is default and how to switch back.

- **Depends on**: T003, T004
- **Requirements**: FR-001, FR-010
- **Entities**: —
- **Contracts**: —

**Steps**:

1. **Update docs** — README.md: in Configuration section add a short 'Local transcription' subsection: asr.backend local|deepinfra, VRAM ~3 GB for large-v3 int8, DEEPINFRA_API_KEY only for deepinfra; update the 'Runs on' table row for Transcription to 'Local GPU (default) or DeepInfra'.
2. **Run tests** — uv run pytest -q from repo root; all green.

**Technical Notes**:

- `README.md`: Stage table and Privacy table mention DeepInfra.

**Acceptance Criteria**:

- [ ] `AC-1` Full test suite passes; README updated.

**Test Scenarios**:

- `TS-1` (integration)
  - Given: all tasks done
  - When: uv run pytest -q
  - Then: exit code 0
  - Verification: automated

