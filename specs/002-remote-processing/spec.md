<!-- GENERATED FILE — DO NOT EDIT BY HAND.
     This file is rendered from the corresponding .yaml artifact and will be
     overwritten the next time it is regenerated. Edit the .yaml source instead. -->

# Feature Specification: Process laptop recordings on the home PC

**Branch**: `002-remote-processing` | **Created**: 2026-11-30 | **Status**: Clarified

**Input**: Ноутбук без NVIDIA GPU: записи митингов с ноутбука обрабатывать на ПК (RTX 3070) по Tailscale/ssh. Ноутбук только записывает; если ПК выключен — запись ждёт, пока ПК станет доступен (локально не обрабатывать). На ПК keepmeet поднимается автоматически для пришедших записей и гасится после обработки. Результаты, голосовые профили и публикация живут на ПК; с ноутбука UI ПК открывается через ssh-туннель.

## User Scenarios & Testing

### User Story 1 - Laptop recording is processed on the PC (Priority: P1)

When a call recorded on the laptop ends and the PC is reachable, the recording is handed over to the PC, which produces the transcript and notes; the laptop does no heavy processing.

**Why this priority**: Core of the request.

**Motivation**:
- **Problem**: The laptop has no capable GPU; processing there is very slow and voice profiles would split between two machines.
- **Value**: Fast, high-quality notes for laptop meetings and one shared set of voice profiles and notes on the PC.
- **Consequence if skipped**: Laptop meetings take tens of minutes to process on CPU or are not processed at all.

**Independent Test**: With the PC reachable, finish a laptop recording and see a completed job with notes in the PC UI while the laptop job shows it was sent.

**Acceptance Scenarios**:

1. **Given** Laptop in remote mode and PC reachable, **When** A recording finishes on the laptop, **Then** Within 1 minute the job appears on the PC and processing starts there; the laptop job is marked as sent to the PC
2. **Given** Recording has separate system and microphone tracks, **When** It is processed on the PC, **Then** Both tracks are used, so the laptop owner's voice is labelled with their name

**Acceptance Criteria**:

- [ ] `AC-1` In remote mode the laptop never starts transcription for its own recordings.
- [ ] `AC-2` A handed-over job is processed on the PC with the same result as a recording made on the PC.
- [ ] `AC-3` Performance and failure: handover of a 30-minute recording completes in under 2 minutes on the home network; an interrupted copy leaves the job waiting and is retried without duplicates on the PC.

**Test Scenarios**:

- `TS-1` (unit)
  - Given: Remote mode, fake remote transport that succeeds; One finished recording job waiting for the PC
  - When: The handover cycle runs
  - Then: Job files and metadata are sent, the PC import is invoked once; Local job status becomes sent-to-PC
  - Verification: automated
- `TS-2` (unit)
  - Given: Job metadata with absolute paths of the laptop
  - When: The PC imports it
  - Then: Paths point to the PC data folder, status is pending, tracks preserved
  - Verification: automated

### User Story 2 - Recordings wait while the PC is off (Priority: P1)

If the PC is off or unreachable, laptop recordings stay queued and are handed over automatically once the PC becomes reachable.

**Why this priority**: Explicit user decision: wait for the PC rather than process locally.

**Motivation**:
- **Problem**: The PC is not always on.
- **Value**: No recording is lost or processed with poor quality on the laptop.
- **Consequence if skipped**: Recordings made while the PC is off would never be processed.

**Independent Test**: Make the PC unreachable, finish a recording, then make it reachable and see the handover happen.

**Acceptance Scenarios**:

1. **Given** PC unreachable, **When** A recording finishes on the laptop, **Then** The job stays in a visible waiting-for-PC state and nothing is processed locally
2. **Given** Jobs waiting for the PC, **When** The PC becomes reachable, **Then** All waiting jobs are handed over oldest first

**Acceptance Criteria**:

- [ ] `AC-4` Waiting jobs survive laptop restarts and are retried at least every minute while waiting.

**Test Scenarios**:

- `TS-3` (unit)
  - Given: Fake transport reporting the PC unreachable
  - When: The handover cycle runs
  - Then: No copy is attempted and the job stays waiting
  - Verification: automated

### User Story 3 - PC starts and stops keepmeet for incoming recordings (Priority: P2)

The PC starts keepmeet on its own when a handed-over recording is waiting, and stops it after processing is idle, like after a PC call.

**Why this priority**: Needed for hands-free flow; relies on US1.

**Motivation**:
- **Problem**: keepmeet on the PC is normally off outside calls.
- **Value**: The user does not have to touch the PC.
- **Consequence if skipped**: Handed-over jobs sit unprocessed until someone opens keepmeet on the PC.

**Independent Test**: With keepmeet stopped on the PC, import a job; keepmeet starts, processes it and stops after the idle period.

**Acceptance Scenarios**:

1. **Given** keepmeet not running on the PC and an imported pending job, **When** The PC watcher runs, **Then** keepmeet starts and processes the job, then stops after the idle period
2. **Given** keepmeet already running on the PC, **When** A job is imported, **Then** Processing starts immediately without a restart

**Acceptance Criteria**:

- [ ] `AC-5` An imported job is processed exactly once whether keepmeet was running or not.

**Test Scenarios**:

- `TS-4` (unit)
  - Given: Server running with a pending job not being processed
  - When: The start-processing request is sent twice
  - Then: Processing is started once; the second request is rejected as already running
  - Verification: automated

### User Story 4 - Open the PC interface from the laptop (Priority: P3)

One shortcut on the laptop opens the PC keepmeet interface securely, to review and publish notes.

**Why this priority**: Convenience.

**Motivation**:
- **Problem**: Notes live on the PC.
- **Value**: Review and publishing from the laptop.
- **Consequence if skipped**: The user must walk to the PC to see notes.

**Independent Test**: Run the shortcut on the laptop and see the PC job list.

**Acceptance Scenarios**:

1. **Given** PC reachable and keepmeet running there, **When** The user runs the shortcut, **Then** The browser shows the PC interface; nothing is exposed on the network

**Acceptance Criteria**:

- [ ] `AC-6` The PC interface is reachable from the laptop only through an encrypted tunnel.

**Test Scenarios**:

- `TS-5` (e2e)
  - Given: PC reachable
  - When: Shortcut is run
  - Then: PC job list opens in the browser
  - Verification: manual


## Edge Cases

- `EC-1` Same job id already exists on the PC → Import is idempotent: an identical job already imported is treated as success; otherwise the import fails with a clear error and the laptop job stays waiting.
- `EC-2` PC goes offline mid-copy → Partial data on the PC is not treated as a job; the laptop retries later.
- `EC-3` The laptop app shows the new statuses → Waiting-for-PC and sent-to-PC are shown as readable statuses; such jobs cannot be retried locally by mistake.

## Functional Requirements

- **FR-001**: The system MUST support a processing mode setting with values local (default) and remote, plus the remote host alias and the remote installation folder. (stories: US1, US2)
- **FR-002**: WHEN processing mode is remote THEN a finished recording MUST become a job in a waiting-for-PC state and MUST NOT be processed locally, including after an app restart. (stories: US1, US2)
- **FR-003**: A background handover on the laptop MUST, at least every 60 s, check that the PC is reachable and hand over each waiting job (oldest first): copy the recording files and metadata, invoke the PC import, then mark the local job sent-to-PC. (stories: US1, US2)
- **FR-004**: The PC MUST provide an import command that places the files into its data folder, rewrites file paths, creates the job as pending and, if keepmeet is running, starts processing through its local interface. (stories: US1, US3)
- **FR-005**: The PC keepmeet MUST expose a request to start processing a pending job that is not already running, rejecting duplicates. (stories: US3)
- **FR-006**: The PC watcher MUST start keepmeet when it is not running and pending jobs exist, and stop it after the existing idle period once processing is done. (stories: US3)
- **FR-007**: Copies MUST be atomic from the PC's point of view: a job only becomes visible on the PC after all its files are present. (stories: US1)
- **FR-008**: The laptop MUST provide a shortcut that opens the PC interface through an ssh tunnel without opening network ports. (stories: US4)
- **FR-009**: The web UI MUST display waiting-for-PC and sent-to-PC statuses and MUST NOT offer local retry for them. (stories: US2)

## Key Entities

- **Processing mode** (`E-1`): local or remote, with remote host alias and remote install folder.
- **Handed-over job** (`E-2`): Job metadata plus its recording files (mix, system and mic tracks) moved from laptop to PC.

## Success Criteria

- **SC-001**: 100% of laptop recordings reach the PC within 2 minutes after both the recording is finished and the PC is reachable. (measured via: Timestamps in laptop and PC logs.)
- **SC-002**: 0 recordings are processed on the laptop in remote mode. (measured via: Laptop job statuses and logs.)
- **SC-003**: Notes for a 15-minute laptop meeting are ready on the PC within 5 minutes of handover. (measured via: PC job timing.)

## Assumptions

- `A-1` The laptop reaches the PC with key-based ssh via the alias 'pc' over Tailscale; the PC ssh session can run the keepmeet CLI.
- `A-2` Job ids are generated so that collisions between devices are practically impossible.
- `A-3` The PC already runs the autopilot watcher from the previous feature.
