<!-- GENERATED FILE — DO NOT EDIT BY HAND.
     This file is rendered from the corresponding .yaml artifact and will be
     overwritten the next time it is regenerated. Edit the .yaml source instead. -->

# Feature Specification: Local speech transcription on the user's GPU

**Branch**: `001-local-asr` | **Created**: 2026-11-30 | **Status**: Clarified

**Input**: Локальная транскрипция в keepmeet (D:\Pet\keepmeet): заменить/дополнить DeepInfra Whisper large-v3 на локальный faster-whisper large-v3 на GPU (RTX 3070, 8 ГБ VRAM). Требования: выбор бэкенда в config.yaml (asr.backend: local|deepinfra, по умолчанию local); DEEPINFRA_API_KEY становится необязательным при local; качество не хуже — та же модель large-v3, compute_type int8_float16, передаётся тот же prompt (имена+vocabulary) как initial_prompt и язык чанка; сохраняется текущий формат результата (слова с таймстемпами, маппинг таймстемпов, cleanup); чанки транскрибируются последовательно одной загруженной моделью (модель грузится один раз на job и выгружается после, освобождая VRAM); не запускать локальную транскрипцию параллельно с pyannote-диаризацией, чтобы влезть в 8 ГБ; keepmeet check показывает активный бэкенд и не требует DeepInfra ключ при local; тесты на выбор бэкенда и формат результата (без GPU — мок модели). Возможность повторно обработать уже записанный митинг (существующий reprocess) должна работать с новым бэкендом.

## User Scenarios & Testing

### User Story 1 - Meeting is transcribed on my own PC without a paid cloud account (Priority: P1)

After a recorded meeting ends, the user gets the same transcript and notes as before, but the speech recognition runs on the user's own graphics card, so no cloud speech account or balance is needed and audio never leaves the PC.

**Why this priority**: Without it the tool produces no notes at all for the user today.

**Motivation**:
- **Problem**: Transcription only works through a paid cloud speech service; with a zero balance every meeting fails at the transcription step and no notes are produced.
- **Value**: Meetings are processed for free and audio stays on the user's machine, while transcript quality stays the same.
- **Consequence if skipped**: The user must keep a funded cloud account and send meeting audio to a third party, or get no notes at all.

**Independent Test**: With no cloud speech key configured, process a recorded meeting file and confirm a transcript with speaker names and notes is produced.

**Acceptance Scenarios**:

1. **Given** Local mode is selected and no cloud speech key is configured, **When** A recorded meeting is processed, **Then** The job completes with a word-timed transcript, speakers assigned and notes generated
2. **Given** A meeting mixing Russian and English, **When** It is processed in local mode, **Then** Each part is transcribed in its own language, as in cloud mode

**Acceptance Criteria**:

- [ ] `AC-1` A meeting is fully processed in local mode with no cloud speech key present.
- [ ] `AC-2` The transcript has the same structure (words with source-recording timestamps, language per word, cleanup applied) as in cloud mode.
- [ ] `AC-3` Participant names and vocabulary hints are used by local recognition just as in cloud mode.
- [ ] `AC-8` Performance and failure: a 15-minute meeting is processed locally in under 5 minutes on an 8 GB GPU, and a recognition failure (e.g. GPU out of memory) marks the job failed with a clear message while keeping the recording for re-processing.

**Test Scenarios**:

- `TS-1` (unit)
  - Given: Local mode selected; Recognition engine replaced by a fake returning fixed words with timestamps
  - When: A chunk is transcribed
  - Then: Returned words carry source-recording timestamps, language and cleaned text in the existing format; The fake received the chunk language and the name/vocabulary hint
  - Verification: automated
- `TS-2` (unit)
  - Given: Local mode selected, fake engine; Several chunks, one ambiguous between two languages
  - When: The whole recording is transcribed
  - Then: Chunks are recognised one after another by a single engine instance loaded once; The ambiguous chunk keeps the more confident language; The engine is released after the job
  - Verification: automated

### User Story 2 - Choose between local and cloud recognition (Priority: P2)

The user can choose in configuration whether speech is recognised locally or in the cloud; local is the default, and the health check shows which one is active.

**Why this priority**: Needed so the change does not break existing cloud users, but the core value is US1.

**Motivation**:
- **Problem**: There is only one recognition path and the health check demands a cloud key even when it is not wanted.
- **Value**: Users with a weak or no GPU can still use the cloud; others run free and private by default.
- **Consequence if skipped**: Users without a capable GPU lose the only working path, or the health check keeps failing for local users.

**Independent Test**: Switch the setting between the two values and run the health check and a fake-engine transcription for each.

**Acceptance Scenarios**:

1. **Given** The recognition setting is absent, **When** The app starts, **Then** Local recognition is used
2. **Given** Cloud recognition is selected but no cloud key is configured, **When** The health check runs, **Then** It reports the missing key as a failure
3. **Given** Local recognition is selected and no cloud key is configured, **When** The health check runs, **Then** It shows local recognition as active and does not fail on the missing key

**Acceptance Criteria**:

- [ ] `AC-4` Default recognition mode is local when the setting is missing.
- [ ] `AC-5` The app starts and the health check passes in local mode without a cloud key.
- [ ] `AC-6` Cloud mode behaves exactly as before.

**Test Scenarios**:

- `TS-3` (unit)
  - Given: Configuration without the recognition setting and without a cloud key
  - When: Configuration is loaded
  - Then: Mode is local and loading does not raise
  - Verification: automated
- `TS-4` (unit)
  - Given: Configuration with cloud mode and no cloud key
  - When: Configuration is loaded
  - Then: A clear configuration error about the missing key is raised
  - Verification: automated

### User Story 3 - Re-process an already recorded meeting (Priority: P2)

A meeting that failed earlier (for example because the cloud balance was empty) can be re-processed and now succeeds in local mode.

**Why this priority**: Directly recovers the user's first real meeting.

**Motivation**:
- **Problem**: Today's recordings failed at transcription and would otherwise be lost.
- **Value**: No meeting already recorded is wasted.
- **Consequence if skipped**: The user loses the notes for meetings recorded before the switch.

**Independent Test**: Re-run a previously failed job from the web UI and confirm it completes.

**Acceptance Scenarios**:

1. **Given** A job that failed at transcription with the cloud engine, **When** The user re-processes it in local mode, **Then** The job completes with transcript and notes

**Acceptance Criteria**:

- [ ] `AC-7` The existing re-process action works unchanged with local recognition.

**Test Scenarios**:

- `TS-5` (e2e)
  - Given: A failed job on disk; Local mode
  - When: The user triggers re-process
  - Then: The job reaches the done state with notes
  - Verification: manual


## Edge Cases

- `EC-1` No compatible GPU is available in local mode → Recognition falls back to the processor with a logged warning; the job still completes, just slower.
- `EC-2` GPU memory runs out while the recognition model is loaded → The job fails with a clear message naming GPU memory; the recording is kept and can be re-processed.
- `EC-3` The recognition model is not yet downloaded → It is downloaded on first use; the job status shows it is still transcribing.
- `EC-4` A recording with no speech → Same as today: empty transcript, no model is loaded.

## Functional Requirements

- **FR-001**: The system MUST support two speech recognition modes, local and cloud, selected in configuration, with local as the default when the setting is absent. (stories: US2)
- **FR-002**: WHEN local mode is selected THEN the system MUST NOT require a cloud speech key at startup, in the health check or during processing. (stories: US1, US2)
- **FR-003**: In local mode the system MUST use the same recognition model family and size as the cloud mode default (large-v3) so transcript quality is not reduced. (stories: US1)
- **FR-004**: In local mode the system MUST pass each chunk's language and the name/vocabulary hint to recognition, as cloud mode does. (stories: US1)
- **FR-005**: Local recognition output MUST be converted to the existing word format (word, raw text, start, end, segments, confidence score) so chunk-to-recording time mapping, language choice for ambiguous chunks and cleanup keep working unchanged. (stories: US1)
- **FR-006**: In local mode the system MUST load the recognition model at most once per job, process chunks sequentially, and release it (freeing GPU memory) when the job ends, including on failure. (stories: US1)
- **FR-007**: In local mode the system MUST NOT run speech recognition and speaker separation on the GPU at the same time. (stories: US1)
- **FR-008**: The health check MUST display the active recognition mode and, in local mode, whether a GPU is usable. (stories: US2)
- **FR-009**: Cloud mode MUST keep its current behaviour, including parallel requests and running alongside speaker separation. (stories: US2)
- **FR-010**: The existing re-process action MUST work with local mode without changes to the user flow. (stories: US3)

## Key Entities

- **Recognition mode** (`E-1`): Configuration value: local or cloud; defaults to local.
- **Chunk recognition result** (`E-2`): Segments, timed words, confidence score and language for one chunk; identical shape for both modes.

## Success Criteria

- **SC-001**: A 15-minute meeting is fully processed in local mode in under 5 minutes on the user's 8 GB graphics card. (measured via: Job timing on a real daily recording.)
- **SC-002**: 0 meetings fail because of a missing or unfunded cloud speech account in local mode. (measured via: Job status after processing with no cloud key.)
- **SC-003**: No meeting audio is sent to any external speech service in local mode. (measured via: No outbound recognition requests during a local-mode job.)
- **SC-004**: All existing automated tests keep passing and new tests cover mode selection and result format. (measured via: Test suite run.)

## Assumptions

- `A-1` The user's graphics card has 8 GB of memory, enough for the large-v3 model in 8-bit precision plus speaker separation when run one after another.
- `A-2` The 'model' choice in settings (best quality vs cheaper) maps to large-v3 vs large-v3-turbo in local mode as well.
- `A-3` Local recognition library and its GPU runtime are already installed as dependencies (used today for language detection).
- `A-4` Processing becomes sequential (recognition, then speaker separation) in local mode; a longer total time is acceptable within SC-001.
